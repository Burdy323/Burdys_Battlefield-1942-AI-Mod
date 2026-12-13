"""assets.py - s8t344: the map build's ASSET AUDIT in the brain (tools/assetaudit.py -> Maps/<key>/assets.json; rules there).
USER 2026-12-05: 'make sure the fix is built into the map generator so this doesn't happen again ... Ideally this is fixed so bots automatically
recognize any vehicle/emplacement on any map automatically'.
  los(team, pos, cp) - the support rule (gunuse SUPPORT, bf42brain _gun_support): True = the build found a line of fire from the gun at pos to point
                       cp (or the gun fires indirect), False = terrain blocks it, None = unknown (no assets.json, gun not listed, point not tested)
  start_lines()      - ASSETS lines for the start log: idle guns (no rule can ever send a man) and vehicles no module can use
  report()           - the audit_report.txt section: the same lists, idle guns with this round's mounts (gunuse 'mounted' events, note_use)
Switch assetaudit (map build step + this module; 0 = no assets.json read, the support rule runs without the line-of-fire table)."""
import json, os, math
ASSET_VER = 2          # = tools/assetaudit.py (2: muzzle height from the data, review s8t344)
GUN_MATCH_M = 3.0      # [D] a gun row this near the asking gun's position is that gun (= gunuse.sync_vehicle_guns map-gun overlap)
START_LINES = 40       # [D] at most this many ASSETS lines in the start log


class Assets:
    def __init__(self, d, path):
        self.d = d; self.path = path; self.guns = d.get("guns") or []; self.vehs = d.get("vehicles") or []
        self.used = {}     # (x, z) rounded -> count of mounts / boardings this round (note_use)
        self._cache = {}

    def _gun_row(self, x, z):
        k = (round(x), round(z))
        if k in self._cache: return self._cache[k]
        best = None
        for g in self.guns:
            p = g.get("pos") or [0, 0, 0]
            d = math.hypot(p[0] - x, p[2] - z)
            if d <= GUN_MATCH_M and (best is None or d < best[0]): best = (d, g)
        self._cache[k] = best[1] if best else None
        return self._cache[k]

    def los(self, team, pos, cp):
        if not pos: return None
        g = self._gun_row(pos[0], pos[2])
        if g is None: return None
        t = g.get("teams") or {}
        u = t.get(str(team))
        if u is None:
            u = t.get("0")
            if u and str(team) == "2" and u.get("t2"): u = u["t2"]   # a template for no team: team 2's uses
        if not u: return None
        if any(s[0] == cp for s in u.get("support") or []): return True
        if any(s[0] == cp for s in u.get("nolos") or []): return False
        return None

    def note_use(self, x, z):
        k = (round(x), round(z)); self.used[k] = self.used.get(k, 0) + 1

    def _use_of(self, p):
        n = 0
        for (x, z), c in self.used.items():
            if math.hypot(x - p[0], z - p[2]) <= GUN_MATCH_M + 1.0: n += c
        return n

    def _items(self):
        """(kind, team, name, pos, text) for every idle gun / unusable vehicle"""
        out = []
        for g in self.guns:
            for ts, u in (g.get("teams") or {}).items():
                if u.get("handler") not in (None, "gun"): continue
                v = str(u.get("verdict") or "")
                if v.startswith("idle"): out.append(("gun", ts, u.get("name"), g.get("pos") or [0, 0, 0], v))
        for e in self.vehs:
            for ts, r in (e.get("teams") or {}).items():
                if r.get("handler") == "none": out.append(("vehicle", ts, r.get("name"), e.get("pos") or [0, 0, 0], str(r.get("why") or "")))
        return out

    def summary(self):
        s = self.d.get("summary") or {}
        return (f"{s.get('map_guns', 0)} map guns, {s.get('vehicle_guns', 0)} gun vehicles, {s.get('vehicle_spawners', 0)} vehicle spawners; "
                f"{s.get('idle_gun_teams', 0)} idle gun/team pairs, {s.get('unusable_vehicle_teams', 0)} unusable vehicle/team pairs, "
                f"{s.get('support_gun_teams', 0)} with support targets (built {self.d.get('made')})")

    def start_lines(self):
        L = [f"ASSETS {self.summary()}"]
        for k, ts, n, p, why in self._items()[:START_LINES]:
            L.append(f"ASSETS {'IDLE gun' if k == 'gun' else 'NO USE vehicle'} {n} team {ts} at ({p[0]:.0f},{p[2]:.0f}): {why}")
        return L

    def report(self):
        L = ["== ASSETS (map build asset audit, tools/assetaudit.py -> assets.json) ==", self.summary()]
        it = self._items()
        if not it: L.append("every gun has a rule that can send a man and every vehicle a module that uses it")
        for k, ts, n, p, why in it:
            u_ = f" - mounted {self._use_of(p)} times this round (gun walks)" if k == "gun" else ""
            L.append(f"  {'IDLE gun' if k == 'gun' else 'NO USE vehicle'} {n} team {ts} at ({p[0]:.0f},{p[2]:.0f}){u_}: {why}")
        return L


def load(maps_dir, log=None):
    """Maps/<key> folder -> Assets or None (no assets.json / another version / unreadable)"""
    p = os.path.join(maps_dir, "assets.json")
    try: d = json.load(open(p))
    except (OSError, ValueError): return None
    if not isinstance(d, dict) or d.get("_ver") != ASSET_VER:
        if log: log(f"ASSETS assets.json version {d.get('_ver') if isinstance(d, dict) else '?'} - not {ASSET_VER}, not read (the next map build redoes it)")
        return None
    return Assets(d, p)
