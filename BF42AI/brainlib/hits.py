"""v26: who hit whom (DLL v65 'dmgp'). Facts (2026-10-26 23:00-23:09, Guadalcanal, 64 bots):
  exe 0x53D45D / 0x53B6FE: projectile +0x120 = owner->vt[0x44]() (id), +0x144 = [owner+0xAC] (team).
  owner = player object [body+0x418] (vt 0x8C44B0; vt[0x44] 0x4094B0 = return [this+0x70]); team [player+0xAC] (1/2).
  pidmap: 41 bots mapped, team field agreed on 93/93 hits by known bots (89 hits by owners not mapped at that moment: dead/respawned/
  in vehicles - UNVERIFIED which).
  Soldier body hits = dmg row hit vtable 0x8EB128 (Berlin dmgrep). Health field NOT found yet (hp30/hpgen/hpwatch: no candidate
  dropped together with a hit).
Gives per-bot hit counts for the aim metric and every bot's team (friend/foe)."""
import struct
from .core import person_row   # s8t347

BODY_VT, PLAYER_VT = 0x8EB128, 0x8C44B0
BANDS = ((10, "0-10"), (25, "10-25"), (50, "25-50"), (1e9, "50+"))   # v36n: distance bands (m) for hit / shot statistics
def dist_band(d): return next(n for lim, n in BANDS if d < lim)
MAX_ROWS_PER_S = 40
HUMAN_PID = 255   # [V s8t73 'HUMAN found via PlayerManager ... id 255']
# s8t345 (switch humanpid; DISCUSS_WITH_BURD 2026-12-04 section 8 'the human is player 255'): on a dedicated server the bots' ids count down from 255,
# so the first bot IS 255 and its hits were logged as the human's (HUMANHIT, human_hits_*). Hits.is_human decides: the 'players' poll (humanrec: it
# lists human players only) when it has reported anyone, else never a bot's id (B row pid / player object), else the tracked human's own id
# (human.py ctx.human_pid), else 255 as before. Switch humanpid 0 = 255 or a polled id, as before.
try:
    from . import switches as _sw45; HUMANPID_ON = _sw45.flag("humanpid", True)
except Exception: HUMANPID_ON = True

# s8t506 HITVEH. FACT [V 14 server rounds]: 'hits by inf / veh / ?' had 0 by vehicles in 4360 hits, while the vehicle gunners counted 516 of their own: a man in a seat is kind 2 too. So the classes air / armor / ship never came
# up: the rule below never held for planes with a bot at the stick, a tank's kill counted as infantry in the learned approaches. RULE [D] (switch hitveh): a shooter in a seat = his vehicle's class. 0 = as before
try:
    from . import switches as _sw506t
    HITVEH_ON = _sw506t.flag("hitveh", True)
except Exception: HITVEH_ON = True
INF_IGNORE_AIR = True   # v59z117 (USER 2026-11-17): soldiers on foot do not react to planes - see Hits.foot_hit; bf42brain sets it from switch inf_air
class Hits:
    def __init__(self, ctx, items):
        self.ctx, self.items = ctx, items
        self.pid = {}            # player id -> botIdx
        self.team = {}           # botIdx -> team (1/2)
        self.total = None; self.next = None; self._t = 0.0; self._tp = 0.0; self._sent = 0
        self.by_bot = {}         # botIdx -> soldier-body hits it scored
        self.by_x = {}           # v35: armor component X (dmg row field 8) -> (time, shooter team, kind) of its last projectile hit
        self.last_hit = {}       # v32c: victim botIdx -> (time, shooter team, 'inf'/'veh'/'?') of the last soldier hit (row[6] = hit body)
        self._air_t = {}; self.human_air_fn = None   # v59z117: see foot_hit
        ctx.on("dmgrep", self._dmgrep); ctx.on("dmgp ", self._dmgp); ctx.on("peek p", self._peek)
    def is_human(self, pid):
        """s8t345: player id pid is a human player's (see HUMANPID_ON above)"""
        if pid is None: return False
        hids = self.ctx.__dict__.get("human_ids") or {}
        if not HUMANPID_ON: return pid == HUMAN_PID or pid in hids
        if hids: return pid in hids
        if pid in self.pid: return False
        hp = self.ctx.__dict__.get("human_pid")
        return pid == hp if hp is not None else pid == HUMAN_PID
    def is_local_human(self, pid):
        """s8t345: pid is THE human the brain tracks (human.py; radio orders) - his own id once found, before that 255 unless a bot has it"""
        if pid is None: return False
        if not HUMANPID_ON: return pid == HUMAN_PID
        hp = self.ctx.__dict__.get("human_pid")
        return pid == hp if hp is not None else (pid == HUMAN_PID and pid not in self.pid)
    def foot_hit(self, i):
        """v59z117 (USER 2026-11-17: 'make it so bot infantry ignore flying planes ... I think it hurts gameplay'): the last hit on soldier i for
        the reactions of a soldier ON FOOT (under-fire cover, hit reaction, defend reaction, flank choice). A hit whose shooter sits in a plane
        (the hit row's shooter class 'air' [V code: _dmgrep kind]; a human shooter: human_air_fn) is no hit for these reactions -> None.
        Gun and vehicle crews read last_hit itself and are not changed. INF_IGNORE_AIR False (switch inf_air = 1) = as before."""
        lh = self.last_hit.get(i)
        if lh is None or not INF_IGNORE_AIR: return lh
        air_ = lh[2] == "air"
        if not air_ and len(lh) > 3 and lh[3] == "H" and self.human_air_fn is not None:
            try: air_ = bool(self.human_air_fn())
            except Exception: self.ctx.inc("foot_hit_exc")
        if not air_: return lh
        if self._air_t.get(i) != lh[0]: self._air_t[i] = lh[0]; self.ctx.inc("inf_plane_hit_ignored")
        return None
    def tick(self, now):
        if now - self._tp > 3.0:                          # refresh player ids / teams from known bodies
            self._tp = now
            for i, inv in list(self.items.inv.items()): self.ctx.send(f"peek p{i}.0 {inv['body'] + 0x418:#x} 4")
        if now - self._t > 1.0: self._t = now; self._sent = 0; self.ctx.send("dmgrep")
        for i, b in self.ctx.bots.items():   # v53o (DLL v102m B field 43): team straight from the player object - crews adopted in their seats have
            tb = b.get("team")              # no inventory body, so the peek route above never learned theirs (s7t9: every adopted crew 'team None')
            if tb in (1, 2) and self.team.get(i) != tb:
                if self.team.get(i) is not None: self.ctx.inc("team_changes")
                self.team[i] = tb; self.ctx.inc("team_from_row")
            pd = b.get("pid")   # v53t (DLL v102s B field 47): player id -> bot (rounds.py / dmg rows name shooters by it); adopted crews had none
            if pd is not None and self.pid.get(pd) != i:
                for k in [k for k, bb in self.pid.items() if bb == i]: self.pid.pop(k)
                self.pid[pd] = i; self.ctx.inc("pid_from_row")
    def _peek(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        i, step = p[1][1:].split("."); i = int(i); v = struct.unpack_from("<I", bytes.fromhex(p[3]), 0)[0]
        if step == "0" and v: self.ctx.send(f"peek p{i}.1 {v:#x} 0xB0")
        elif step == "1":
            raw = bytes.fromhex(p[3])
            if struct.unpack_from("<I", raw, 0)[0] != PLAYER_VT: return
            pid, team = struct.unpack_from("<I", raw, 0x70)[0], struct.unpack_from("<I", raw, 0xAC)[0]
            ro_ = self.ctx.__dict__.get("rowown")   # s8t509 ROWOWN: a dead man's old body belongs to somebody else by now
            if ro_ is not None and ro_.foreign(i, pid): self.ctx.inc("rowown_peek"); return
            for k in [k for k, b in self.pid.items() if b == i]: self.pid.pop(k)
            old = self.team.get(i)
            if old is not None and old != team:                  # v40g: a bot index changing team (index reuse after respawn? UNVERIFIED)
                self.ctx.inc("team_changes")
                if self.ctx.rn("team_changes") <= 30: self.ctx.log(f"TEAMCHANGE bot{i} team {old} -> {team} (player id {pid})")
            self.pid[pid] = i; self.team[i] = team
    def _dmgrep(self, data):
        try: tot = int(data.split("total=")[1].split()[0])
        except (IndexError, ValueError): return
        if self.next is None: self.next = tot                # only hits from now on
        self.total = tot
        while self.next < tot and self._sent < MAX_ROWS_PER_S:
            if tot - self.next > 250: self.next = tot - 250   # ring holds 256
            self.ctx.send(f"dmgp {self.next}"); self.next += 1; self._sent += 1
    def _muzzle(self, i, hx):
        """v35f (user 20:59: where does the shot really start - eye/reticle or barrel?): projectiles must keep their start point for the
        damage fall-off with distance (distToStartLoseDamage). Look in the projectile copy for float triples within 3 m of the shooter's
        position point; tally (offset, dy rounded to 0.05 m). A field that matches on many hits = the start point; dy = its height."""
        import struct as _st
        b = self.ctx.bots.get(i)
        if not b: return
        n = min(0x80, len(hx) // 8)                     # the DLL prints each dword as 8 hex digits (owner parsed the same way)
        f = [_st.unpack("<f", _st.pack("<I", int(hx[8 * k:8 * k + 8], 16)))[0] for k in range(n)]
        tl = self.__dict__.setdefault("mz", {})
        for o in range(0, n - 2):
            x, y, z = f[o], f[o + 1], f[o + 2]
            if abs(x - b["x"]) < 3 and abs(z - b["z"]) < 3 and abs(y - b["y"]) < 3 and not (x == 0 and y == 0 and z == 0):
                k = (o * 4, round((y - b["y"]) / 0.05) * 0.05); tl[k] = tl.get(k, 0) + 1
        self.ctx.inc("muzzle_rows")
        if self.ctx.stats["muzzle_rows"] in (20, 60, 150):
            top = sorted(tl.items(), key=lambda kv: -kv[1])[:8]
            self.ctx.log(f"MUZZLE after {self.ctx.stats['muzzle_rows']} shooter-known hits: (projectile offset, dy over shooter pos point): count " + " ".join(f"+{k[0]:#x},{k[1]:+.2f}:{v}" for k, v in top))
    def _dmgp(self, data):
        if "proj=" not in data: return
        row = data.split("row=")[1].split()[0].split(","); hx = data.split("proj=")[1].strip()
        if len(row) < 8 or len(hx) < 8 * 0x52: return
        self.ctx.inc("hits_all")
        try:   # v59z39 (USER s8t73: 'Watch what I did when I got into a tank to help train the AI'): hits scored by the human (player id 255, HUMAN log)
            pid_h = int(hx[8 * 0x48:8 * 0x48 + 8], 16)
            if self.is_human(pid_h):   # v59z57: any human the 'players' poll reported; s8t345: never a bot's id (is_human)
                body_ = int(row[7], 16) == BODY_VT; self.ctx.inc("human_hits_" + ("soldier" if body_ else "other"))
                hm_ = getattr(self, "human", None); vb_ = int(row[6], 16)
                vi_ = next((k for k, inv in self.items.inv.items() if inv.get("body") == vb_), None) if body_ else None
                bv_ = self.ctx.bots.get(vi_) if vi_ is not None else None
                dd_ = ((bv_["x"] - hm_.pos[0]) ** 2 + (bv_["z"] - hm_.pos[2]) ** 2) ** 0.5 if (bv_ and hm_ is not None and hm_.pos) else None
                if vi_ is not None and dd_ is not None: self.ctx.__dict__.setdefault("human_hit_d", {})[vi_] = (__import__("time").time(), dd_)   # v59z121: humanrec kill distance
                hk_ = (row[7], int(__import__("time").time())) if not body_ else None   # v59z57 (s8t109: one expack's fragments filled the 400-line cap)
                hd_ = self.__dict__.setdefault("_hh_seen", {})
                if hk_ is not None and hk_ in hd_: hd_[hk_] += 1; self.ctx.inc("human_hit_dedup")
                elif self.ctx.stats.get("human_hit_log", 0) < 400:
                    if hk_ is not None:
                        hd_[hk_] = 1
                        if len(hd_) > 200: [hd_.pop(q) for q in list(hd_)[:100]]
                    self.ctx.inc("human_hit_log")
                    self.ctx.log(f"HUMANHIT {'soldier bot' + str(vi_) if body_ else 'object vt ' + row[7]}" + (f" at {dd_:.0f} m" if dd_ is not None else "")
                                 + (f" victim state {(self.ctx.plan.get(vi_) or {}).get('state')} pose {bv_.get('pose')}" if bv_ else ""))
        except (ValueError, IndexError, TypeError): pass
        if int(row[7], 16) != BODY_VT: return
        self.ctx.inc("hits_soldier")
        st = int(hx[8 * 0x51:8 * 0x51 + 8], 16)              # v31: projectile +0x144 = shooter team (parsed like the owner at +0x120)
        vb0 = int(row[6], 16)
        vi0 = next((k for k, inv in self.items.inv.items() if inv.get("body") == vb0), None)   # s8t347: items.inv holds person rows too (DLL v105r)
        if vi0 is None or person_row(vi0, self.ctx.bots.get(vi0)):   # v33b: victim is not an AI bot (e.g. the user observing); s8t347: or another human player
            self.ctx.inc("hits_on_nonbot" if vi0 is None else "hits_on_person")
            try:   # v59z57: a human player's body (the only non-bot soldiers) - shooter, kind, weapon for humanrec's death cause
                i_ = self.pid.get(int(hx[8 * 0x48:8 * 0x48 + 8], 16))
                if i_ is not None and i_ in self.ctx.bots:
                    k_ = "inf" if self.ctx.bots[i_]["kind"] == 2 and self.ctx.bots[i_].get("veh") in (None, "0x00000000", "0") else "veh"
                    if k_ == "veh":
                        vt_ = getattr(self, "vtype_of", None); vc_ = vt_(self.ctx.bots[i_].get("veh")) if vt_ is not None else None
                        if vc_: k_ = vc_
                    wn_ = self.items.current_name(i_) if k_ == "inf" else None
                    rec_ = self.ctx.__dict__.setdefault("hits_on_human", []); rec_.append((__import__("time").time(), i_, k_, wn_)); del rec_[:-60]
            except Exception: self.ctx.inc("hits_human_rec_exc")
            if vi0 is None: return   # s8t347: a person row goes on (last_hit / splash threat / kill credit like any soldier row)
        if st in (1, 2): self.ctx.inc(f"hits_team{st}")
        owner = int(hx[8 * 0x48:8 * 0x48 + 8], 16); i = self.pid.get(owner)
        kind = "?" if i is None or i not in self.ctx.bots else ("inf" if self.ctx.bots[i]["kind"] == 2 and not (HITVEH_ON and self.ctx.bots[i].get("veh") not in (None, "0x00000000", "0")) else "veh")   # v32c (user 19:20: vehicles kill most)
        if kind == "veh":   # v59z55 (USER s8t107: do planes / tanks change fights?): the shooter's vehicle class -> air / armour / ship / veh
            vt_ = getattr(self, "vtype_of", None)
            vc_ = vt_(self.ctx.bots[i].get("veh")) if vt_ is not None else None
            if vc_: kind = vc_
        vb_h = int(row[6], 16); vi_h = next((k for k, inv in self.items.inv.items() if inv.get("body") == vb_h), None)
        hids_ = self.ctx.__dict__.get("human_ids") or {}
        if owner in hids_ and vi_h is not None:   # v59z55: a hit by a human player (any id the 'players' poll reported) -> kill credit at the death
            self.ctx.__dict__.setdefault("human_last_hit", {})[vi_h] = (__import__("time").time(), owner)
            hr_ = getattr(self, "humanrec", None)
            if hr_ is not None: hr_.note_hit(owner)
        if st in (1, 2): self.ctx.inc(f"hits_team{st}_{kind}")
        self.by_x[int(row[8], 16)] = (__import__("time").time(), st, kind)
        self.x2body = getattr(self, "x2body", {}); self.x2body[int(row[8], 16)] = int(row[6], 16)   # v35b: armor component -> soldier body
        vb = int(row[6], 16); vi = next((k for k, inv in self.items.inv.items() if inv.get("body") == vb), None)
        if vi is not None:   # v59z59: + the shooter (bot index, 'H' = a human player, None = unknown) - perception.danger turns it into a threat position
            sh_ = i if i is not None else ("H" if self.is_human(owner) else None)   # s8t345: is_human (was owner == 255 or a polled id)
            self.last_hit[vi] = (__import__("time").time(), st, kind, sh_)
            sf_ = getattr(self, "splash_fn", None)   # v59z227 (bf42brain _splash_hit, switch splashsp): a hit from a splash-gun vehicle -> the victim team's splash threat
            if sf_ is not None:
                try: sf_(vi, sh_, kind)
                except Exception: self.ctx.inc("splash_hit_exc")
        if i is None: self.ctx.inc("hits_unknown_shooter"); return
        if vi is not None and i in self.ctx.bots and vi in self.ctx.bots:   # v36n (user 22:42: native AI wins at 25-50 m): hit distance per team
            a, v = self.ctx.bots[i], self.ctx.bots[vi]
            self.ctx.inc(f"hd_t{st}_{dist_band(((a['x'] - v['x']) ** 2 + (a['z'] - v['z']) ** 2) ** 0.5)}")
        self._muzzle(i, hx)
        self.by_bot[i] = self.by_bot.get(i, 0) + 1
        if i in (getattr(self, "gunners", None) or {}):
            self.ctx.inc("gun_hits")   # v50c: hits scored by a brain gunner (bf42brain sets hits.gunners = gunner.st)
            if (self.ctx.bots.get(i) or {}).get("gnest") == 1: self.ctx.inc("gun_veh_hits")   # v51e: of which by vehicle MG gunners
        if vi is not None and vi in self.ctx.bots and self.ctx.bots[vi].get("veh") not in (None, "0x00000000", "0"): self.ctx.inc("hits_on_gunner")   # v50d: victim sat in a vehicle / gun
        pl = self.ctx.plan.get(i)
        if pl and pl.get("state") == "FIGHT": self.ctx.inc("hits_brain")     # scored while the brain was fighting with it
