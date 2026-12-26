"""v59z44 ONE SWITCH FILE (USER 2026-11-08: 'there are a lot of text files ... that only contain a line of code/a number to activate or
deactivate a line of code. Is it possible that we combine all of these into 1 annotated text file?').
BF42AI\\switches.txt: one 'name = value' per line, '#' starts a comment (whole line or after the value), blank lines ignored. Test files with
several rows (airtest, ferrytest, ladtest, climbtest) use ';' between rows: 'airtest = level Midway; pilots 4'. Empty value = the file was empty.
Lookup order [D]: switches.txt, then the old single file <name>.txt (kept working so nothing breaks while old files are still in the folder),
then the code's default. The DLL reads 'hotkeys' and 'autobrain_*' from the same file (bf42ai.c swGet)."""
import os
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(HERE, "switches.txt")
_vals = None
_none = {}   # s8t498 (slow loop [V 12-22 03:19:06]: 0.39 s in open() of a file that does not exist - bf42brain._objmap asks 'objnonative' every loop): name -> until when a missing old file is not looked for again
NONE_S = 60.0


def _parse(text):
    out = {}
    for line in text.splitlines():
        s = line.split("#", 1)[0].strip() if not line.lstrip().startswith("#") else ""
        if not s or "=" not in s: continue
        k, v = s.split("=", 1); k = k.strip().lower()
        if k: out[k] = v.strip()
    return out


def values():
    global _vals
    if _vals is None:
        try: _vals = _parse(open(FILE, encoding="utf-8-sig", errors="replace").read())
        except OSError: _vals = {}
    return _vals


def has(name): return name.lower() in values()


def raw(name):
    """the switch's text: switches.txt value, else the old <name>.txt file's content; OSError when neither exists (callers' old except paths)"""
    v = values()
    if name.lower() in v: return v[name.lower()]
    now = time.monotonic()
    if _none.get(name, 0.0) > now: raise FileNotFoundError(name)
    try: return open(os.path.join(HERE, name + ".txt")).read()
    except OSError: _none[name] = now + NONE_S; raise


def flag(name, default):
    """on/off switch: anything but '0' = on; missing = default"""
    try: return raw(name).strip() != "0"
    except OSError: return default


def rows(name):
    """test-spec rows (lists of words): switches.txt value split at ';', else the old file's non-comment lines; OSError when neither exists"""
    v = values()
    if name.lower() in v: return [r.split() for r in v[name.lower()].split(";") if r.strip()]
    return [l.split() for l in open(os.path.join(HERE, name + ".txt")).read().splitlines() if l.strip() and not l.lstrip().startswith("#")]


def set_value(name, value):
    """rewrite one switch's value in switches.txt, keeping its comment; True when the line was found"""
    try: lines = open(FILE, encoding="utf-8-sig").read().splitlines()
    except OSError: return False
    for n, line in enumerate(lines):
        if line.lstrip().startswith("#") or "=" not in line: continue
        k = line.split("=", 1)[0].strip().lower()
        if k != name.lower(): continue
        cm = line.split("#", 1)[1] if "#" in line.split("=", 1)[1] else None
        lines[n] = f"{line.split('=', 1)[0].rstrip()} = {value}" + (f"   #{cm}" if cm is not None else "")
        open(FILE, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        values()[name.lower()] = str(value); return True
    return False
