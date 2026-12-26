"""BF42AI (tools/pybundle.py): sys.path as a normal Python install builds it. The embedded Python's ._pth file leaves out the started script's
folder (s8t448) and the current folder for -c / -m / stdin / the prompt (s8t451: 'python -m x' found no x in the current folder), and ignores
PYTHONPATH (s8t450: tools/mapbuild.py gives its steps numpy / scipy (BF42AI/pylib) that way; USER Tarawa 2026-12-16 01:27: vclear / worldnav /
wayout / shoregen 'No module named numpy'). The ._pth file also sets sys.flags.safe_path in every run, so -P is read from the command line
(sys.orig_argv); it sets sys.flags.isolated / ignore_environment as well, while the PYTHON* variables still act [V s8t451 test], so -I / -E
are read there too. As in a normal install: -P / -I / PYTHONSAFEPATH add no folder, -E / -I skip PYTHONPATH."""
import sys, os


def _bf42_path():
    a0 = sys.argv[0] if sys.argv else ""; oa = list(getattr(sys, "orig_argv", None) or [])[1:]
    cl = set(); k = 0
    while k < len(oa):   # the interpreter's own options, up to the script / -c / -m / -
        x = oa[k]
        if x == "-" or not x.startswith("-"): break
        if x.startswith("--"): k += 2 if x == "--check-hash-based-pycs" else 1; continue
        f = x[1:]; stop = False
        for j, ch in enumerate(f):
            if ch in "cm": stop = True; break
            if ch in "PIE": cl.add(ch)
            elif ch in "WX":
                if j == len(f) - 1: k += 1   # its value is the next argument
                break
        if stop: break
        k += 1
    noenv = bool(cl & {"I", "E"}); safe = bool(cl & {"P", "I"}) or bool(not noenv and os.environ.get("PYTHONSAFEPATH"))
    ent = None
    if not safe:
        if a0 in ("-c", ""): ent = ""   # -c / the prompt: '' (the current folder at import time)
        elif a0 in ("-m", "-"): ent = os.getcwd()
        elif os.path.isdir(a0) or (os.path.isfile(a0) and a0.lower().endswith((".pyz", ".pyzw", ".zip"))): ent = os.path.abspath(a0)
        elif os.path.isfile(a0): ent = os.path.dirname(os.path.abspath(a0))
    i = 0
    if ent is not None:
        if ent in sys.path: sys.path.remove(ent)
        sys.path.insert(0, ent); i = 1
    if not noenv:
        for p in [q for q in os.environ.get("PYTHONPATH", "").split(os.pathsep) if q]:
            if p not in sys.path: sys.path.insert(i, p); i += 1


try:
    _bf42_path()
except Exception:
    pass
del _bf42_path
