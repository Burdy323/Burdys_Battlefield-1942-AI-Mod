"""s8t337 TRAP AUDIT - the brain's side (USER 2026-12-04: 'I will be releasing this mod, so I want the mod to be able to audit and fix issues on its own without
having to come to you for tests'). tools/trapaudit.py (map build, MAPGEN_VER 22) writes Maps/<key>/traps.json: for every soldier spawn, gun (and the place a man
stands when he leaves it) and kit spawner, whether a soldier's body walks from there to the open walking map. This module reads it at brain start:
  - the walking-map cells are applied by brainlib/navrules ('trap' evidence, open + soft) - not here;
  - links(): the jump links over the low wall of a shut-in pocket (sandbag ring, spawn slot) for Mover.add_links ('t' keys; a link that fails JUMPSPOT_FAILS
    times is off for the run as any learned link, and the stuck ledger, brainlib/stuckaudit.py, can switch it off for good: stuck_audit.json 'trap_off');
  - shut guns / kits: no body room within reach and no low wall to jump - with switch trapshut 1 gunuse / spawnsel send nobody there, kitpick skips the kit
    (default 0 = listed in audit_report.txt only: the static model cannot see every way in - Broodseinde 10 of 41 guns where the walking map is blocked round
    them; the stuck ledger's gun_off / kit_off acts on play evidence through the same lists).
Fail safe: no file / another version / switch 'trapuse' 0 = as before."""
import json, os, math

TRAP_VER = 1
GUN_M = 1.5    # [D] a live gun this near a listed gun position is that gun (vehicle guns spawn where their spawner stands)
KIT_M = 1.5    # [D] a ground kit this near a listed kit spawner is that kit


def _ledger_on():
    """the stuck ledger's remedies act (switches stuckaudit and selffix; review: 0 = no remedy acts, trap_off included)"""
    try:
        from . import switches as _sw
    except Exception:
        try: import switches as _sw
        except Exception: return True
    return _sw.flag("stuckaudit", True) and _sw.flag("selffix", True)


def load(lvl, log=print):
    """-> the traps.json dict (with 'trap_off' of stuck_audit.json applied to the links) or None"""
    try: d = json.load(open(os.path.join(lvl, "traps.json")))
    except (OSError, ValueError): return None
    if not isinstance(d, dict) or d.get("_ver") != TRAP_VER: return None
    try: off = (json.load(open(os.path.join(lvl, "stuck_audit.json"))).get("trap_off") or {}) if _ledger_on() else {}
    except (OSError, ValueError, AttributeError): off = {}
    d["links"] = [l for l in (d.get("links") or []) if isinstance(l, list) and len(l) >= 5 and str(l[4]) not in off]
    d["_off"] = len(off)
    return d


def links(d):
    """[(take-off x, z, direction x, z, key)] for Mover.add_links"""
    out = []; seen = set()
    for l in (d or {}).get("links") or []:
        try:
            if str(l[4]) in seen: continue
            out.append((float(l[0]), float(l[1]), float(l[2]), float(l[3]), str(l[4]))); seen.add(str(l[4]))
        except (TypeError, ValueError, IndexError): pass
    return out


def shut_guns(d):
    """[(x, z)] gun positions with state 'shut' (gun rows: name, index, gun x, gun z, entry x, y, z, state, detail)"""
    out = []
    for r in (d or {}).get("guns") or []:
        try:
            if r[7] == "shut": out.append((float(r[2]), float(r[3])))
        except (TypeError, ValueError, IndexError): pass
    return out


def shut_kits(d):
    """[(x, y, z)] kit spawner positions with state 'shut' (kit rows: name, mode, x, y, z, state, detail)"""
    out = []
    for r in (d or {}).get("kits") or []:
        try:
            if r[5] == "shut": out.append((float(r[2]), float(r[3]), float(r[4])))
        except (TypeError, ValueError, IndexError): pass
    return out


def near(pts, x, z, r):
    for p in pts or ():
        if abs(p[0] - x) <= r and abs(p[-1] - z) <= r and math.hypot(p[0] - x, p[-1] - z) <= r: return True
    return False


def summary(d):
    """one log line"""
    st = (d or {}).get("stats") or {}
    return (f"open {len((d or {}).get('open') or {})} jump {len((d or {}).get('jump') or {})} cells, {len((d or {}).get('links') or [])} jump links"
            + (f" ({d.get('_off')} switched off by the stuck ledger)" if (d or {}).get("_off") else "")
            + f", shut guns {len(shut_guns(d))} kits {len(shut_kits(d))} | " + ", ".join(f"{k} {v}" for k, v in sorted(st.items())))
