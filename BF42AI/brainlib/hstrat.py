"""v59z86 PLAYER STRATEGY (USER 2026-11-13, on 'Flanks and strategy are not learned from you directly ... nothing turns "this player took the
airfield first by the east road" into a commander lesson': 'add this please').
FACTS [V code, v59z85]: per human and round the recorder kept captures [(time, point)], seconds inside each point and a trail sampled every 6 s
(humans_round.json, overwritten each round; rounds.jsonl) - nothing read them back; the commanders' attack priorities came from the distance
rank, the known defenders, cmdlearn's own capture rates and replay files; an infantryman's route to a point is the cheapest walk on the
map (threat.waypoint: + cost where known enemies look and where the team's players died).
DESIGN [D], one file per map, Maps/<level>/human_strategy.json, written at every round end / brain stop, read at the next brain start:
  1 WHICH POINT: every capture a human player takes part in counts 1 for (team, point), 2 when it is that player's FIRST capture of the round.
    With STRAT_MIN_CAPS or more counted for a team, the commander multiplies a point's attack priority by 1 + STRAT_W x (the point's share of
    them) - the points players go for (first) get more squads; nothing is taken from the others.
  2 BY WHICH ROUTE: the recorder keeps each human's on-foot path (a point every PATH_STEP_M, the last PATH_KEEP_S; cleared at his death). At
    his capture the part that leads to the flag - back from the capture while the points are continuous (gap <= PATH_GAP_M), within
    APPR_R_M of the flag and younger than APPR_MAX_S - is stored as an approach route of (team, point) if it is APPR_MIN_M long and starts
    APPR_START_M or more from the flag (the newest APPR_KEEP per team and point are kept).
    a) threat.py: a team's walking-cost field toward that point costs APPR_OFF_COST more per 1 m step on every cell that is NOT within
       APPR_HALF_M of one of the routes, inside the distance from the flag the routes cover - bots walking to that point take the players'
       way in unless it is a much longer walk; exposure / death costs still apply on top.
    b) tactics.py: a fire-and-movement squad's lane ends at the route's point ENTRY_M from the flag (entry()), so its bounds come in from
       the side the players came from.
  3 ONE SQUAD ONLY (v59z87, USER 2026-11-13 on 'It may pull bots onto one line': 'Is there anyway to make sure this does not happen by
    default if the AI learns a player flanking route?'). FACT [V code v59z86]: the approach cost sat in the team's ONE field toward the
    point, so every bot of the team walking there took the corridor. Now [D]: 2a and 2b apply to the members of ONE squad per team and
    point - flank_squad(): among the squads the commander has attacking that point, the one nearest the newest route's start; it keeps the
    job while it keeps that task. Every other squad attacking the point, and every bot outside a squad, walks and bounds as before v59z86
    (threat.py keeps the ordinary field and the approach field side by side). No commander -> nobody uses the routes.
Vehicle routes are not part of this (human_drive.json already makes driven cells cheaper for bot vehicles). Switch humanstrat."""
import json, math, os, time

STRAT_ON = True
STRAT_MIN_CAPS, STRAT_W, FIRST_W = 3.0, 0.4, 2.0
PATH_STEP_M, PATH_KEEP_S, PATH_GAP_M = 2.0, 300.0, 15.0
APPR_R_M, APPR_MAX_S, APPR_MIN_M, APPR_START_M, APPR_KEEP, APPR_THIN_M = 250.0, 240.0, 40.0, 60.0, 8, 4.0
APPR_HALF_M, APPR_OFF_COST, ENTRY_M = 10, 5, 100.0
FLANK_EVERY_S = 5.0   # [D] v59z87: the flank squad of a (team, point) is re-checked this often


class HStrat:
    def __init__(self, ctx, lvl_dir, nav):
        self.ctx, self.nav = ctx, nav
        self.path = os.path.join(lvl_dir, "human_strategy.json") if lvl_dir else None
        self.d = {}; self.dirty = False; self._ov = {}; self.cmd = None; self._fl = {}   # cmd: the commander (set by bf42brain); _fl: (team, point) -> (time, squad id)
        try: self.d = json.load(open(self.path)) if self.path else {}
        except (OSError, ValueError): self.d = {}
        self.caps = self.d.setdefault("caps", {}); self.appr = self.d.setdefault("approach", {})
        try:   # s8t347 (learnstore note): stored routes lose the player name; the cleaned file is written at the next save
            from .learnstore import ANON, scrub_strategy
            if ANON and scrub_strategy(self.d): self.dirty = True
        except Exception: pass
        nr = sum(len(v) for v in self.appr.values()); nc = sum(float(v) for v in self.caps.values())
        if nr or nc: ctx.log(f"HSTRAT {nc:.0f} player capture marks on {len(self.caps)} team / point pairs, {nr} approach routes on {len(self.appr)} ({self.path}; rounds {self.d.get('rounds', 0)})")
    # ---- learning (humanrec calls) ----
    def note_capture(self, team, cp, pts, first, name=""):
        """a human took part in team's capture of cp; pts = his on-foot path [(time, x, z)], oldest first"""
        if not STRAT_ON or team not in (1, 2): return
        k = f"{team}|{cp}"; self.caps[k] = round(float(self.caps.get(k, 0.0)) + (FIRST_W if first else 1.0), 2); self.dirty = True
        c = (getattr(self.nav, "cps", None) or {}).get(cp); rt = []
        if c and pts:
            t1 = pts[-1][0]; prev = None
            for t_, x, z in reversed(pts):
                if t1 - t_ > APPR_MAX_S or math.hypot(x - c[0], z - c[1]) > APPR_R_M or (prev is not None and math.hypot(x - prev[0], z - prev[1]) > PATH_GAP_M): break
                if not rt or math.hypot(x - rt[-1][0], z - rt[-1][1]) >= APPR_THIN_M: rt.append([round(x, 1), round(z, 1)])
                prev = (x, z)
            rt.reverse()
        ln = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(rt, rt[1:])); d0 = math.hypot(rt[0][0] - c[0], rt[0][1] - c[1]) if rt else 0.0
        ok = ln >= APPR_MIN_M and d0 >= APPR_START_M
        if ok:
            L = self.appr.setdefault(k, []); L.append(dict({"pts": rt, "when": time.strftime("%Y-%m-%d")}, **({"by": name} if name else {}))); del L[:-APPR_KEEP]; self._ov.pop((team, cp), None)   # s8t347: 'by' only with a name (anonplayers 0)
        self.ctx.inc("hstrat_capture"); self.ctx.inc("hstrat_route" if ok else "hstrat_route_short")
        self.ctx.log(f"HSTRAT {name or 'player'} took part in team {team}'s capture of {cp}{' (his first of the round)' if first else ''}: mark {self.caps[k]:.0f}; "
                     + (f"approach route {ln:.0f} m on foot from ({rt[0][0]:.0f},{rt[0][1]:.0f}), {d0:.0f} m out, bearing {math.degrees(math.atan2(rt[0][0] - c[0], rt[0][1] - c[1])):.0f} from the flag - stored ({len(self.appr[k])} for this point)"
                        if ok else f"no approach route (on-foot path {ln:.0f} m, starts {d0:.0f} m from the flag - needs {APPR_MIN_M:.0f} m and {APPR_START_M:.0f} m)"))
    def save(self):
        if not self.path or not self.dirty: return
        self.d["rounds"] = int(self.d.get("rounds") or 0) + 1
        self.d["note"] = "v59z86 brainlib/hstrat.py: caps = '<team>|<point>' -> player capture marks (first capture of a round counts 2); approach = on-foot routes players took to a point they captured"
        tmp = self.path + ".tmp"; json.dump(self.d, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path); self.dirty = False
        self.ctx.log(f"HSTRAT saved -> {self.path} ({sum(len(v) for v in self.appr.values())} approach routes, capture marks {self.caps})")
    # ---- use ----
    def att_mul(self, team, cp):
        """commander: attack priority factor of cp for team, 1.0 .. 1 + STRAT_W"""
        if not STRAT_ON: return 1.0
        tot = sum(float(v) for k, v in self.caps.items() if k.startswith(f"{team}|"))
        if tot < STRAT_MIN_CAPS: return 1.0
        return 1.0 + STRAT_W * float(self.caps.get(f"{team}|{cp}", 0.0)) / tot
    def routes(self, team, cp): return [r["pts"] for r in self.appr.get(f"{team}|{cp}", []) if len(r.get("pts") or []) >= 2] if STRAT_ON else []
    def has(self, team, cp): return bool(self.routes(team, cp))
    def nroutes(self, team, cp): return len(self.routes(team, cp))
    def flank_squad(self, team, cp, now):
        """v59z87: the id of the ONE squad of team that takes the players' way to cp, or None"""
        cm = self.cmd
        if cm is None or not self.has(team, cp): return None
        c = self._fl.get((team, cp))
        if c and now - c[0] < FLANK_EVERY_S: return c[1]
        att = [q for q in (getattr(cm, "sq", {}).get(team) or {}).values() if q.get("members") and q.get("task") and q["task"][0] == "attack" and q["task"][1] == cp]
        cur = c[1] if c else None; sid = cur if any(q["id"] == cur for q in att) else None
        if sid is None and att:
            r0 = self.routes(team, cp)[-1][0]
            def d_(q):
                r = cm._ref(q); return math.hypot(r[0] - r0[0], r[1] - r0[1]) if r else 1e9
            q = min(att, key=d_); sid = q["id"]; self.ctx.inc("hstrat_flank_squad")
            if self.ctx.stats.get("hstrat_flank_log", 0) < 80:
                self.ctx.inc("hstrat_flank_log")
                self.ctx.log(f"HSTRAT team {team}: sq{sid} takes the players' way to {cp} (starts at ({r0[0]:.0f},{r0[1]:.0f}), {min(d_(q), 9999):.0f} m from the squad); the other {len(att) - 1} squads attacking it keep their own routes")
        self._fl[(team, cp)] = (now, sid); return sid
    def uses(self, team, cp, i):
        """v59z87: bot i walks to cp by the players' way - only as a member of the flank squad"""
        cm = self.cmd; k = cm.of.get(i) if cm is not None else None
        return bool(k) and k[0] == team and k[1] == self.flank_squad(team, cp, time.time())
    def entry(self, team, cp, frm=None):
        """tactics: the point of the newest approach route about ENTRY_M from the flag (the side the players came in from), or None"""
        R = self.routes(team, cp); c = (getattr(self.nav, "cps", None) or {}).get(cp)
        if not R or not c: return None
        best = min(R[-1], key=lambda p: abs(math.hypot(p[0] - c[0], p[1] - c[1]) - ENTRY_M))
        return (best[0], best[1]) if math.hypot(best[0] - c[0], best[1] - c[1]) >= ENTRY_M * 0.5 else None
    def apply(self, team, cp, cc):
        """threat: cell costs cc (bytearray, 1 m cells of the walking map) + APPR_OFF_COST off the players' approach corridor near cp -> a new
        bytearray, or cc itself when there is no route / no numpy"""
        R = self.routes(team, cp)
        if not R: return cc
        try:
            import numpy as np
            nv = self.nav; w, h = nv.w, nv.h; ov = self._ov.get((team, cp))
            if ov is None:
                c = nv.cps[cp]; cx, cz = c[0] - nv.x0, c[1] - nv.z0
                rmax = min(APPR_R_M, max(math.hypot(r[0][0] - c[0], r[0][1] - c[1]) for r in R))
                zz, xx = np.ogrid[0:h, 0:w]; band = (xx - cx) ** 2 + (zz - cz) ** 2 <= rmax * rmax
                cor = np.zeros((h, w), dtype=bool); H = APPR_HALF_M
                for r in R:
                    for a, b in zip(r, r[1:]):
                        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / 3.0))
                        for j in range(n + 1):
                            px, pz = int(a[0] + (b[0] - a[0]) * j / n - nv.x0), int(a[1] + (b[1] - a[1]) * j / n - nv.z0)
                            cor[max(0, pz - H):max(0, pz + H + 1), max(0, px - H):max(0, px + H + 1)] = True
                cor[max(0, int(cz) - 30):int(cz) + 31, max(0, int(cx) - 30):int(cx) + 31] = True   # the flag's own surroundings stay free
                ov = self._ov[(team, cp)] = (band & ~cor).astype(np.uint16).reshape(-1) * APPR_OFF_COST
                self.ctx.inc("hstrat_overlay"); self.ctx.log(f"HSTRAT team {team} walks to {cp} by the players' approach: {len(R)} routes, corridor {int(cor.sum())} cells, +{APPR_OFF_COST} per step on {int((ov > 0).sum())} other cells within {rmax:.0f} m of the flag")
            a = np.frombuffer(bytes(cc), dtype=np.uint8).astype(np.uint16)
            if a.size != ov.size: return cc
            return bytearray(np.minimum(255, a + ov).astype(np.uint8).tobytes())
        except Exception as e:
            self.ctx.inc("hstrat_overlay_exc")
            if self.ctx.rn("hstrat_overlay_exc") <= 3: self.ctx.log(f"HSTRAT overlay failed {e!r}")
            return cc
