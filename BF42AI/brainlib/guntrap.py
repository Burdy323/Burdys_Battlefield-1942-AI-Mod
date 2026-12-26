"""s8t498 GUNTRAP: fixed guns whose way out is a wall. FACTS [V BF1918 server rounds 2026-12-22]: the game puts a man who leaves a gun exactly at the template's setSoldierExitLocation (77er_Flak -1/0/-2, 3erGer77er
1.5/1/-0.8, L24Fahrpanzer 0.03/1.46/-2 ...); at 12 guns of Amiens and Broodseinde that is inside a trench or sandbag wall: moved 0.00 m under full throttle, every ray from him hits nothing (he is inside the mesh);
bot36 stood there 488 s, bot12 three times 122-265 s, bot47 242 s - about 2400 bot-s in the two rounds. The map build's gun-exit check looks at the gun's own place and says 'ok'.
RULES [D] (switch guntrap): (a) a man who left a fixed gun and stays within TRAP_MOVE_M for TRAP_S after a stuck report, or for WALK_S in which his plan walks him to a flag or a gun (bot59: first stuck report 199 s after he left), gets back in (E; his exit place is within the gun's entry reach) and serves it from then
on; s8t502 (c) for HOT_S after a catch nobody is ordered out of that gun ([V Amiens 2026-12-22 21:19-21:23, bunker gun (1112,676), 6 caught / 21 got away in all]: bot50 left it for 'idle 25 s', stood in
the wall 10-20 s, was put back, five times in a row: 69 of the round's 153 stuck seconds); (b) the gun is remembered (Maps/<level>/guntrap.json: men caught / men who got away); one with more men caught than got away is given to nobody any more (GunUse.shut_pts) and who sits in it is not ordered out."""
import json, math, os, time
TRAP_S, WALK_S, TRAP_MOVE_M, FREE_M, WATCH_S, BACK_S, BACK_N, SAME_M = 10.0, 20.0, 1.2, 4.0, 240.0, 4.0, 5, 1.5
HOT_S = 240.0   # s8t502 [D]
# s8t509 GUNRETRY. FACT [V Maps/*/guntrap.json]: 17 guns were shut for good, 9 of them after a single catch - a shut gun gets no man any more, so nothing could ever open it again. RULE [D] (switch gunretry): shut from BAD_N catches on when they are at least twice the
# escapes; after RETRY_N rounds the gun is tried again (one catch less than needed is left on its account: the next catch shuts it again). A single catch still puts the man back and keeps him there for HOT_S.
BAD_N, RETRY_N, FULL_S = 2, 10, 300.0
try:
    from . import switches as _sw
    GUNTRAP_ON = _sw.flag("guntrap", True)
    RETRY_ON = _sw.flag("gunretry", True)
except Exception: GUNTRAP_ON = RETRY_ON = True


class GunTrap:
    def __init__(self, ctx, lvl, gunuse=None):
        self.ctx = ctx; self.gu = gunuse; self.w = {}; self.fp = os.path.join(lvl, "guntrap.json") if lvl else None; self.g = []; self.dirty = False; self.hot = {}; self.now = -1e9; self.t0 = time.time()   # g: [x, z, caught, got away]
        try: self.g = [[float(e[0]), float(e[1]), int(e[2]), int(e[3]), int(e[4]) if len(e) > 4 else 0] for e in json.load(open(self.fp))["guns"]] if self.fp else []
        except (OSError, ValueError, KeyError, TypeError, IndexError): self.g = []
        for e in self.g:
            if self._bad(e): self._shut(e)
    @staticmethod
    def _bad(e): return (e[2] >= BAD_N and e[2] >= 2 * e[3]) if RETRY_ON else e[2] > e[3]
    def round_end(self):
        """s8t509 GUNRETRY: a round is over (one under FULL_S counts for nothing)"""
        n = 0; t, self.t0 = self.t0, time.time()
        if self.t0 - t < FULL_S: return
        for e in self.g if RETRY_ON else ():
            if not self._bad(e): continue
            e[4] += 1; self.dirty = True
            if e[4] >= RETRY_N: e[2], e[3], e[4] = BAD_N - 1, 0, 0; self._shut(e); n += 1
        if n: self.ctx.log(f"GUNTRAP {n} shut guns are tried again after {RETRY_N} rounds"); self.ctx.inc("guntrap_retry", n)
        if self.dirty: self.save()
    def _row(self, x, z, make=False):
        for e in self.g:
            if abs(e[0] - x) <= SAME_M and abs(e[1] - z) <= SAME_M: return e
        if make: e = [round(x, 1), round(z, 1), 0, 0, 0]; self.g.append(e); return e
        return None
    def _shut(self, e):
        if self.gu is None: return
        L = [q for q in (getattr(self.gu, "shut_pts", None) or []) if tuple(q) != (e[0], e[1])]
        self.gu.shut_pts = L + [(e[0], e[1])] if self._bad(e) else L
    def known(self, x, z):
        e = self._row(x, z); return e is not None and self._bad(e)
    def stays(self, st):
        """the seat state of a gunner (gunner.st[i]) -> True: his gun lets nobody out"""
        p = ((st or {}).get("sp") or {}).get("pos"); return bool(GUNTRAP_ON and p and (self.known(p[0], p[2]) or self.now < self.hot.get((round(p[0]), round(p[2])), -1e9)))
    def left(self, i, st, now):
        """the man is out of his gun (gunner.drop)"""
        p = ((st or {}).get("sp") or {}).get("pos")
        if GUNTRAP_ON and p: self.w[i] = dict(g=(p[0], p[2]), t=now, p=None, n=0, tp=-1e9, wk=0.0, tl=now, ss=(getattr(self.ctx, "stuck_at", None) or {}).get(i))
    def _walks(self, i):
        """his plan walks him somewhere (not: holds, takes cover, waits)"""
        return ((getattr(self.ctx, "plan", None) or {}).get(i) or {}).get("state") in ("OBJ", "MOVE") or i in (getattr(self.gu, "walk", None) or ())
    def _book(self, w, k):
        if w.get("bk"): return
        w["bk"] = True; e = self._row(*w["g"], make=True); e[k] += 1; self.dirty = True; self._shut(e)
    def tick(self, now, seated=()):
        self.now = now
        for i, w in list(self.w.items()):
            b = self.ctx.bots.get(i)
            if b is None or b.get("x") is None or now - w["t"] > WATCH_S + BACK_N * BACK_S: self.w.pop(i, None); continue
            if i in seated or b.get("bseat"):
                if now - w["t"] > 1.5:
                    if w["n"]: self.ctx.inc("guntrap_back"); self.ctx.log(f"GUNTRAP bot{i} is back in his gun at ({w['g'][0]:.0f},{w['g'][1]:.0f})" + (" and stays there" if self.known(*w["g"]) else ""))
                    self.w.pop(i, None)
                continue
            if b.get("kind") != 2: self.w.pop(i, None); continue   # dead
            x, z = b["x"], b["z"]
            dt = min(1.0, now - w["tl"]); w["tl"] = now
            if getattr(self.ctx, "frozen", False): w["p"] = None
            if w["p"] is None: w["p"] = (x, z, now); w["wk"] = 0.0; continue
            if self._walks(i): w["wk"] += dt
            d = math.hypot(x - w["p"][0], z - w["p"][1])
            if d >= TRAP_MOVE_M:
                if math.hypot(x - w["g"][0], z - w["g"][1]) >= FREE_M or d >= FREE_M:
                    if d < 12.0 and not w["n"]: self._book(w, 3)   # he walked away (12 m at once = a new life)
                    self.w.pop(i, None); continue
                w["p"] = (x, z, now); w["wk"] = 0.0; continue
            if not ((now - w["p"][2] >= TRAP_S and (getattr(self.ctx, "stuck_at", None) or {}).get(i) != w["ss"]) or w["wk"] >= WALK_S): continue
            if w["n"] == 0:
                self._book(w, 2); self.ctx.inc("guntrap_caught"); self.hot[(round(w["g"][0]), round(w["g"][1]))] = now + HOT_S
                self.ctx.log(f"GUNTRAP bot{i} got out of the gun at ({w['g'][0]:.0f},{w['g'][1]:.0f}) into a wall ({x:.1f},{z:.1f}): {now - w['p'][2]:.0f} s without a step - back into the gun" + ("; nobody else is sent there" if self.known(*w["g"]) else " (others got away from it)"))
            if now - w["tp"] >= BACK_S and w["n"] < BACK_N: w["n"] += 1; w["tp"] = now; self.ctx.send(f"ctl {i} 0 0 0"); self.ctx.send(f"use {i}"); self.ctx.inc("guntrap_use")
        if self.dirty: self.save()
    def save(self):
        self.dirty = False
        if not self.fp: return
        try:
            with open(self.fp + ".new", "w") as fh: json.dump({"note": "s8t498 GUNTRAP: fixed guns [x, z, men caught at the way out, men who got away, rounds shut] (brainlib/guntrap.py)", "guns": self.g}, fh)
            os.replace(self.fp + ".new", self.fp)
        except OSError: self.ctx.inc("guntrap_save_exc")
