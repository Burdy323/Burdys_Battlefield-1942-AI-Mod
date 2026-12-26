"""s8t441 DOORCHECK (switch doorcheck, 0 = off): which open cell of the walking map a building's way-in point belongs to - Maps/<level>/doors.json, made by tools/doorcheck.py.
A way-in point whose nearest open cell lies behind a wall has the nearest one it can be walked to from, or is no way in at all. Used by tools/bldlinks.py (paths through buildings) and spots.attach_doors / bwalk."""
import os, json
try: from . import switches as _sw
except ImportError: import switches as _sw
ON = _sw.flag("doorcheck", True)


def load(folder, n, log=lambda s: None):
    """-> {node: (x, z) metre corner of its cell, or None = no way in}; {} without a file that fits this building map"""
    if not ON: return {}
    try:
        fp_ = os.path.join(folder, "doorcells.json")   # s8t459 DOORCELLS: the build's own file (was doors.json, which brainlib/breach.py's door cache wrote over)
        d = json.load(open(fp_ if os.path.exists(fp_) else os.path.join(folder, "doors.json")))
        if int(d.get("n", -1)) != n: log(f"DOORCHECK {os.path.basename(fp_) if os.path.exists(fp_) else 'doors.json'} belongs to another building map ({d.get('n')} / {n} nodes) - not used"); return {}
        q = {int(k): (tuple(v) if v else None) for k, v in d["cell"].items()}; log(f"DOORCHECK {sum(1 for v in q.values() if v is None)} way-in points behind a wall left out, {sum(1 for v in q.values() if v)} with another open cell"); return q
    except FileNotFoundError: return {}
    except Exception as e: log(f"DOORCHECK not loaded: {e!r}"); return {}


def cell(dc, nav, k, x, z, r):
    """the open cell of way-in point k at (x, z) within r cells, or None"""
    if not dc or k not in dc: return nav.open_k(x, z, r)
    v = dc[k]
    if v is None: return None
    c = nav._k(v[0] + 0.5, v[1] + 0.5); return c if c is not None and not nav.grid[c] and max(abs(int(x // 1) - int(v[0])), abs(int(z // 1) - int(v[1]))) <= r else None