"""v31 (user 2026-10-27 14:43): A/B test - one side run by the Python brain, the other by the native game AI, to tune the brain until it
beats the native AI. brainteam.txt (BF42AI folder): 'allies' | 'axis' | 'both' (default, no file) | 'none' (brain plans nothing: baseline).
Facts used: team id per bot = [player+0xAC] (1/2, hits.py, VERIFIED 93/93 hits); projectile +0x144 = shooter team (VERIFIED, HANDOFF
22:51). Which id is Allies/Axis is NOT assumed: it is read from the kits the bots of each team carry (item names containing 'Allies' /
'Axis', e.g. KnifeAllies / GrenadeAxis, base game). DLL v68: 'wlock 2' + 'wlockbot i 1' locks item presses only for brain-team bots.
Metrics per team: soldier hits scored (projectile team), deaths (soldier object of a bot changes, or its health reads 0)."""
import os
from . import switches as _sw
from .core import person_row   # s8t347

SEL_LOCK_S = 5.0   # v40u DESIGN (user choice 15:47): native AI may not change items for this long after a brain select

class AB:
    def __init__(self, ctx, items, hits, health, here):
        self.ctx, self.items, self.hits, self.health = ctx, items, hits, health
        try: self.mode = _sw.raw("brainteam").strip().lower() or "both"
        except OSError: self.mode = "both"
        self.side = {}          # team id -> 'allies' / 'axis' (from kits)
        self.sol = {}           # botIdx -> last soldier object
        self.dead = set()       # (botIdx, sol) already counted
        self._t = 0.0; self.locked = {}; self.dt = {}; self.spawn_t = {}
        self.hp_next = None; self._th = 0.0; self.hpev_ok = False     # v35: DLL v74 health-change recorder
        ctx.on("hpev ", self._hpev)
        ctx.log(f"AB mode: {self.mode}")
    def brain_team(self):
        if self.mode in ("both", "none"): return None
        for t, sd in self.side.items():
            if sd == self.mode: return t
        # v59z54: kit names on Pacific / mod maps may carry no 'Allies' / 'Axis' -> engine convention team 1 = axis, team 2 = allies
        # [V Iwo Jima s8t99: TICKETS t1 = the Japanese HUD number; hits.py team1 = axis]
        if not self.side:
            if not getattr(self, "_conv_log", False): self._conv_log = True; self.ctx.log("AB sides not identified from kits - using team 1 = axis, team 2 = allies")
            return 2 if self.mode == "allies" else 1
        return -1                               # one side identified, the other not -> brain controls nobody
    def native_team(self):
        """v59z54: the team the native AI plays (DLL 'nativeteam'), 0 when the brain plays both / none"""
        bt = self.brain_team()
        return (3 - bt) if bt in (1, 2) else 0
    def set_mode(self, mode, why):
        if mode != self.mode: self.ctx.log(f"AB mode {self.mode} -> {mode}: {why}"); self.mode = mode
    def controlled(self, i):
        if person_row(i, self.ctx.bots.get(i)): return False   # s8t347: a human player's row (DLL v105r personRows) is seen, never commanded - also while dead (no row)
        if self.mode == "both": return True
        if self.mode == "none": return False
        bt = self.brain_team(); return bt is not None and bt != -1 and self.hits.team.get(i) == bt
    def tick(self, now):
        # side of each team id from kit names
        # v36l (run 22:21: team 2 = allies from bot1, then team 1 = allies from ONE bot (bot20) -> both teams 'allies', brain controlled nobody):
        # vote per bot index (latest kit), assign a side only with >= 3 votes and >= 3x the other side, never the side the other team has.
        if not hasattr(self, "_votes"): self._votes = {}
        for i, t in list(self.hits.team.items()):
            names = " ".join(self.items.by_index(i).values())
            sd = "allies" if ("Allies" in names and "Axis" not in names) else "axis" if ("Axis" in names and "Allies" not in names) else None
            if sd: self._votes[i] = (t, sd)
        for t in (1, 2):
            if t in self.side: continue
            c = {"allies": 0, "axis": 0}
            for (tt, sd) in self._votes.values():
                if tt == t: c[sd] += 1
            for sd, other in (("allies", "axis"), ("axis", "allies")):
                if c[sd] >= 3 and c[sd] >= 3 * c[other] and self.side.get(3 - t) != sd:
                    self.side[t] = sd; self.ctx.log(f"AB team {t} = {sd} (kit votes allies/axis {c['allies']}/{c['axis']})")
        if now - self._th > 0.5: self._th = now; self.ctx.send(f"hpev {self.hp_next or 0}")
        # deaths (polled health 0; only while the DLL health-change recorder is not answering)
        for i, b in self.ctx.bots.items():   # v35d: always (recorder showed 0 soldier deaths in run 20:46 - soldier damage bypasses setHealth 0x4BBF80?)
            if b["kind"] != 2: continue
            s = b.get("sol"); old = self.sol.get(i); t = self.hits.team.get(i)
            recent = now - self.dt.get(i, -1e9) < 8.0     # v31b: one death per bot per 8 s (run 14:53: soldier change and stale health 0 double-counted)
            if False and old and old != s and int(old, 16) and (i, old) not in self.dead and t and not recent:   # v34c: OFF - BF42AI.log shows
                # 117 RELINK/REMAP lines in 6 min (soldier objects re-linked between bot slots) -> a soldier change is NOT a death
                self.dt[i] = now
                self.dead.add((i, old)); self.ctx.inc(f"deaths_team{t}"); self.ctx.inc("death_by_sol"); self._death(i, t, now); self._dlog(i, t, f"soldier {old} -> {s}")
            h = self.health.hp.get(i)
            if h and h[0] <= 0 and h[2] > self.spawn_t.get(i, 0) + 0.5 and s and (i, s) not in self.dead and t and not (now - self.dt.get(i, -1e9) < 8.0):   # v33b: health read in this life
                self.dt[i] = now
                self.dead.add((i, s)); self.ctx.inc(f"deaths_team{t}"); self.ctx.inc("death_by_hp"); self._death(i, t, now); self._dlog(i, t, f"health {h[0]:.1f}/{h[1]:.0f}")
            if old is not None and old != s and s and int(s, 16): self.spawn_t[i] = now     # new soldier object = (re)spawn
            self.sol[i] = s
        # per-bot item lock for the brain team only
        # v33c (user 19:46: AT bots kept the pistol and stopped reacting): lock item presses ONLY while the brain controls the bot
        # (it has a plan). Locked after a hand-back, the native AI could not take its AT weapon back and its plan stalled.
        if self.mode != "none":
            for i, b in self.ctx.bots.items():
                if b["kind"] != 2 or person_row(i, b): continue   # s8t347: no wlockbot for a human player's row
                # v40u (user 15:47, a16 bot4 pistol -> Bazooka 7x right after hand-backs): also lock for 5 s after the brain's last item select
                want = 1 if (self.controlled(i) and (i in self.ctx.plan or now - self.ctx.__dict__.get("sel_t", {}).get(i, -1e9) < SEL_LOCK_S)) else 0
                if self.locked.get(i) != want or now - self._t > 3.0: self.locked[i] = want; self.ctx.send(f"wlockbot {i} {want}")
            if now - self._t > 3.0: self._t = now
    def _hpev(self, data):
        """v35: every health DECREASE of any armor component (DLL v74, setHealth 0x4BBF80 - all damage sources). Death = old > 0, new <= 0.
        Victim = bot whose soldier body's component (health.comp) is X; killer = the last projectile hit on X within 0.5 s, else 'other'
        (explosion / non-projectile damage)."""
        try: tot = int(data.split("total=")[1].split()[0])
        except (IndexError, ValueError): return
        self.hpev_ok = True
        if self.hp_next is None: self.hp_next = tot; return
        x2bot = {}
        b2x = dict(self.health.comp); b2x.update({b: X for X, b in getattr(self.hits, "x2body", {}).items()})   # v35b: + components seen in hit rows
        for body, X in b2x.items():
            i = next((k for k, inv in self.items.inv.items() if inv.get("body") == body), None)
            if i is not None: x2bot[X] = i
        import time as _t
        now = _t.time()
        for ent in data.split("|", 1)[1].split():
            q, X, o, n, age = ent.split(","); self.hp_next = max(self.hp_next, int(q) + 1); X = int(X, 16); o, n = float(o), float(n)
            i = x2bot.get(X); t = self.hits.team.get(i) if i is not None else None
            if t: self.ctx.inc(f"dmgtaken_team{t}", o - n)
            if not (o > 0 >= n): continue
            if True:                                   # v35d: recorder deaths only logged (diagnostics), not counted
                self.ctx.inc("hpev_deaths_seen"); continue
            if t is None:
                self.ctx.inc("death_unmapped"); self.ctx.inc("unmaplog")
                if self.ctx.stats["unmaplog"] <= 25:   # v35c diagnostics: is the unmapped component a soldier's (seen in a soldier hit row)?
                    xb = getattr(self.hits, "x2body", {}).get(X)
                    self.ctx.log(f"AB unmapped death X={X:#x} max?={o:.1f}->{n:.1f} soldierHitRow={'yes body %#x' % xb if xb else 'no'} botForBody={next((k for k, inv in self.items.inv.items() if inv.get('body') == xb), None) if xb else None}")
                continue
            self.ctx.inc(f"deaths_team{t}"); self.ctx.inc("death_by_hpev")
            lh = self.hits.by_x.get(X); ev_t = now - int(age) / 1000.0
            k = f"{lh[1]}_{lh[2]}" if lh and -1.0 < lh[0] - ev_t < 2.5 else "other"   # v35b: hit rows are fetched up to ~1-2 s late (dmgrep 1 Hz)
            self.ctx.inc(f"killedby_team{t}_{k}")
            self._dlog(i, t, f"health {o:.1f} -> {n:.1f} (recorder), killer {k}")
            self._human_credit(i, t, now)   # v59z56: this death path never reached the human kill credit (s8t109: human kills 0, killedby_team1_2_? 31)
    def _death(self, i, t, now):
        """v32c: who killed it (last soldier hit within 5 s: shooter team + infantry/vehicle). (Spawn-death metric removed - user 19:23.)"""
        lh = self.hits.last_hit.get(i)
        k = f"{lh[1]}_{lh[2]}" if lh and lh[0] > self.spawn_t.get(i, 0) else "unknown"   # v33b: last hit in this life (deaths are often seen late, at the respawn)
        self.ctx.inc(f"killedby_team{t}_{k}")
        self._human_credit(i, t, now)
    def _human_credit(self, i, t, now):
        """v59z55/v59z56: human kill credit (humanrec.py) - the last hit on the bot in this life, its time and the bot's spawn time"""
        f_ = self.ctx.__dict__.get("on_bot_death")
        if f_ is None: return
        lh = self.hits.last_hit.get(i)
        try: f_(i, t, now, last_t=(lh[0] if lh else None), spawn_t=self.spawn_t.get(i, 0.0))
        except Exception: self.ctx.inc("humanrec_death_exc")
    def _dlog(self, i, t, how):
        self.ctx.inc("deathlog")
        if self.ctx.rn("deathlog") <= 40: self.ctx.log(f"AB death bot{i} team{t}: {how}")
    def lock_mode(self): return "0" if self.mode == "none" else "2"     # v33c: always per-bot (see tick)
    def summary(self):
        s = self.ctx.stats; parts = []
        for t in sorted(set(list(self.side) + [1, 2])):
            h, d = s.get(f"hits_team{t}", 0), s.get(f"deaths_team{t}", 0)
            who = "BRAIN" if self.brain_team() == t or self.mode == "both" else ("native" if self.mode != "both" else "")
            parts.append(f"team{t} {self.side.get(t, '?')} {who}: soldier hits {h}, deaths {d}, hits/death {h / max(1, d):.2f}")
        ex = " | hits by inf/veh/? " + " ".join(f"team{t}:{s.get(f'hits_team{t}_inf',0)}/{s.get(f'hits_team{t}_veh',0)}/{s.get(f'hits_team{t}_?',0)}" for t in (1, 2))
        ex += " | deaths killed by (team_kind) " + " ".join(f"team{t}[" + ",".join(f"{k[len(f'killedby_team{t}_'):]}:{v}" for k, v in sorted(s.items()) if k.startswith(f"killedby_team{t}_")) + "]" for t in (1, 2))
        ex += f" | damage taken team1/team2 {s.get('dmgtaken_team1',0):.0f}/{s.get('dmgtaken_team2',0):.0f} | deaths via recorder {s.get('death_by_hpev',0)} unmapped {s.get('death_unmapped',0)}"
        return f"AB {self.mode} | " + " | ".join(parts) + ex + f" | deaths by soldier change/health 0: {s.get('death_by_sol',0)}/{s.get('death_by_hp',0)}"
