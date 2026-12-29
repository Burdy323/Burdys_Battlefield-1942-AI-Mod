"""s8t442 SECONDCORE - route searches and cost maps on other processor cores

USER 2026-12-14: 'Are there any other aspects of the mod that could use optimization ... bots for example may perform more effectively and with even less delay action to action' -> step 2 of 3.
FACTS [V logs]: a Python process thinks on one core. On Hastings (round 12-12 23:32) 8-10 ms of each 33 ms loop went to vehicle route searches (post_vplan 4.1-4.9), rebuilt walking maps
(post_navfield 1.5-5.2) and danger maps (post_threat 1.0-1.7), each cut into slices so that one loop does not get too long: a vehicle's route took up to 1 s (the queue 2.4 s), and after a door
/ bad link the walking map of ONE point took 22-55 s, all 8 points 239 s ('NAVREGRID 8 point fields ... in 238.9 s') - until then men walked by the old one.
RULES [D]: two or three helper processes (this file run as a program): 'routes' (two of them from ROUTES2_CORES processors on; a search goes to the one with fewer waiting) - vehicle route searches (vnav.step, smoothing included), 'fields' - walking-cost maps (nav._clean_gen, nav.point_field,
nav.coarse_field, threat._field_gen; scipy when there is one, else the same Python search). The brain sends the job and goes on; the answer is taken in a later loop. The helpers hold copies of the maps;
what changed since the last job is sent before it (Helper.sync). The same code and data give the same routes (tools/sim/secondcheck.py compares them).
No helper (switch secondcore 0, fewer than CORES_MIN processors, not ready yet, broke off too often) -> the brain does the job itself in slices, as before (s8t511 HELPERLIFE: below). A helper ends when the brain ends
(its input closes)."""
import array, math, os, pickle, queue, struct, subprocess, sys, threading, time, zlib
try: from brainlib.oneway import code as _lc   # s8t510 ONEWAY
except ImportError: from oneway import code as _lc   # (the map tools load the modules by themselves)
CORES_MIN = 4; ROUTES2_CORES = 8; JOB_MAX_S = 8.0; CRC_EVERY_S = 2.0; DROP_S = 6.0; STAT_S = 60.0; INF = 65535
# s8t511 HELPERLIFE. FACTS [player report 2026-12-27, BattleGroup42 4408-race_to_lyon, 8 threads, Wine]: 'SECONDCORE routes: ended (5 jobs in a row without an answer)' after 2-3 minutes, both
# route helpers off for the rest of the round, then 33 vehicles in VQUEUE, longest wait ~2 min, crews standing still 32-47 % of the time (9-11 % with JOB_MAX_S 40, LATE_MAX 1000). CAUSE [V code]:
# the 8 s ran from the moment a job was handed over, waiting behind other jobs included, and five jobs handed over together ran out in one loop: a helper that was hard at work was given up for
# good, and its whole queue fell on the brain, which is far slower at it. RULES [D]: (1) a helper says when it begins a job and, during long searches, every BEAT_S; only one that has work and says
# nothing for HANG_S is given up; (2) a helper that broke off is started again (RESTART_MAX a round in all), its jobs go to the other one or wait for it (RESTART_WAIT_S), a job that saw
# JOB_LIVES helpers end is done in the brain; (3) a route search not even begun after JOB_MAX_S may come back to the brain, ONE at a time; (4) a search nobody asks for any more is broken off
# s8t513 CROUTE (brainlib/croute.py, croute.c): the helpers search land routes in C - the same routes in a small part of the time
try: from . import switches as _swcr; CROUTE = _swcr.flag("croute", True)
except Exception:
    try: from brainlib import switches as _swcr; CROUTE = _swcr.flag("croute", True)
    except Exception: CROUTE = True
def _fastnav(c):
    if not CROUTE: return c
    from brainlib import croute; return croute.fast(c)
HANG_S, BEAT_S, BEAT_CELLS = 60.0, 1.0, 5000; RESTART_MAX, RESTART_WAIT_S, JOB_LIVES = 4, 15.0, 2
WAIT = "wait"   # a map generator yields this while a helper works on its map (nav.clean_tick: nothing to do in this loop)
NOT_SENT = frozenset(("mesh", "mesh5", "hard", "free", "slip", "slip1", "slip_near", "gates", "prior", "burned", "rc", "wetf", "_pl", "_ro", "_hnp", "road_rows", "_plc", "vdy", "vdj", "vdc", "_fpl", "_fdry"))   # vnav: not read by a search
# s8t500 FASTROUTE (switch fastroute). FACTS [V server round bf1918 Amiens 11:26-11:37, 687 searches]: 44 vehicles waited longer than 1 s for their route, 23 longer than 2 s (up to 5.9 s): (1) 13
# searches stopped at 60001 cells - the field is dear where enemy guns look (tankpos.py) - and were made a second time without those prices; (2) a gun crew's search of 82 cells waited
# 4.4 s behind long ones. RULES [D]: here, off the brain's core, a search may look at FAR_CAP times as many cells; a goal within NEAR_CELLS planner cells is searched before the far ones
try: from . import switches as _sw500; FASTROUTE = _sw500.flag("fastroute", True)
except Exception: FASTROUTE = True
FAR_CAP, NEAR_CELLS = 3, 60
EACH_TIME = ("lw", "learned", "opened", "hd")   # vnav: small tables changed in place while driving


# ---------------------------------------------------------------- the cost function of a route search as data (f.d) and back
def cost_of(d, vn, steep=None):
    """descriptor (crew.extra_fn, mineway.soften, escape.extra, climbcap.wrap ... put it on their functions as .d) -> the same function; steep = the set climbcap's rule fills"""
    if d is None: return None
    k_ = d[0]
    if k_ == "threat":
        mine, stamp, C = d[1], d[2], d[3]; xz = vn.xz
        def f(k):
            if k in mine: return None
            if not stamp: return 0.0
            x, z = xz(k); return stamp.get((int(x // C), int(z // C)), 0.0)
        return f
    if k_ == "expo":   # s8t489 TANKPOS: a byte per cell x quantum on top of the cost below it
        B, q, ex = d[1], d[2], cost_of(d[3], vn, steep)
        def f(k):
            e = ex(k) if ex else 0.0
            return None if e is None else e + B[k] * q
        return f
    if k_ == "block": mc = d[1]; return lambda k: None if k in mc else 0.0
    if k_ == "mine": mc, core, cx, rx = d[1:5]; return lambda k: (cx if k in core else rx) if k in mc else 0.0
    if k_ == "soft": mc, mf, ex = d[1], cost_of(d[2], vn, steep), cost_of(d[3], vn, steep); return lambda k: mf(k) if k in mc else (ex(k) if ex is not None else 0.0)
    if k_ == "zone":
        cells, dear, ex = d[1], d[2], cost_of(d[3], vn, steep)
        def f(k):
            e = ex(k) if ex else 0.0
            return None if e is None else e + (dear if k in cells else 0.0)
        return f
    if k_ == "steep":
        cap, ex = d[1], cost_of(d[2], vn, steep); br = getattr(vn, "ubr", None) or (); gr = _grade(vn)
        def f(k):
            if k not in br and gr(k) >= cap: steep.add(k); return None
            return ex(k) if ex else 0.0
        return f
    if k_ == "unless": a, b = cost_of(d[1], vn, steep), cost_of(d[2], vn, steep); return lambda k: None if a(k) is None else b(k)
    raise ValueError(k_)
_GR = [None, None]
def _grade(vn):
    if _GR[0] is not vn:
        from .climbcap import ClimbCap
        c = ClimbCap.__new__(ClimbCap); c.vn = vn; c.g = {}; _GR[0], _GR[1] = vn, c
    return _GR[1].grade


# ================================================================ in the brain
class Helper:
    """one helper process; put() a job, take() its answer in a later loop"""
    def __init__(self, here, name, ctx=None, n0=0, again=False):
        self.here = here; self.t0 = self.t_tick = time.time(); self.begun = set(); self.heard = False; self.quiet = 0.0; self.again = again   # s8t511 HELPERLIFE
        self.name = name; self.ctx = ctx; self.p = None; self.dead = None; self.up = False; self.n = n0; self.open = {}; self.res = {}; self.sent = {}; self.keep = {}; self.q = queue.SimpleQueue(); self.busy_ms = 0.0; self.done = 0; self.lat = 0.0; self.lat_max = 0.0
        try:
            fl = 0x08000000 | 0x00004000 if os.name == "nt" else 0   # no window, below normal priority (the game and the brain come first)
            self.p = subprocess.Popen([sys.executable, os.path.abspath(__file__), name], cwd=here, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=fl, close_fds=True)
            threading.Thread(target=self._write, daemon=True).start(); threading.Thread(target=self._read, daemon=True).start()
        except Exception as e: self.dead = repr(e); self._log(f"SECONDCORE {name}: not started {e!r} - the brain does these jobs itself")
    def _log(self, s):
        if self.ctx is not None: self.ctx.log(s)
    def _inc(self, k, n=1):
        if self.ctx is not None: self.ctx.inc(k, n)
    def ready(self): return self.up and self.dead is None
    def _write(self):
        try:
            while True:
                m = self.q.get()
                if m is None: break
                try: b = pickle.dumps(m, 5)
                except Exception as e:   # a table changed while it was written out: a job goes back to the brain, the maps are sent anew
                    if m[1]: self.res[m[1]] = (False, f"not sent {e!r}", 0.0, time.time())
                    self.sent = {}; continue
                self.p.stdin.write(struct.pack("<I", len(b))); self.p.stdin.write(b); self.p.stdin.flush()
        except Exception as e: self.dead = self.dead or f"write {e!r}"
        try: self.p.stdin.close()
        except Exception: pass
    def _read(self):
        try:
            r = self.p.stdout
            while True:
                h = r.read(4)
                if len(h) < 4: break
                m = pickle.loads(r.read(struct.unpack("<I", h)[0])); self.heard = True
                if m[0] == "at": self.begun.add(m[1])   # s8t511: at work on job m[1]
                elif m[0] == "up": self.info = m[1]; self.t_up = time.time(); self.up = True
                else: self.res[m[0]] = m[1:] + (time.time(),)   # id -> (ok?, value, ms of work, when it came)
        except Exception as e: self.dead = self.dead or f"read {e!r}"
        self.dead = self.dead or "its output closed"
    def stop(self): self.dead = self.dead or "stopped"; self.q.put(None)
    def kill(self, why):
        """s8t511: given up; the process is ended by force (it may no longer read its input)"""
        self.dead = self.dead or why; self.q.put(None)
        try: self.p.kill()
        except Exception: pass
    def put(self, kind, prio, *a):
        self.n += 1; now = time.time(); self.open[self.n] = [now, now, kind]; self.q.put((prio, self.n, kind, a)); return self.n
    def take(self, i, max_s=None):
        """-> None = not there yet, (True, value) = the answer, (False, why) = do it yourself. max_s: a job not begun after this long is taken back"""
        r = self.res.pop(i, None); o = self.open.get(i); now = time.time()
        if r is not None:
            self.open.pop(i, None); self.done += 1; self.busy_ms += r[2]
            if o is not None: d = r[3] - o[0]; self.lat += d; self.lat_max = max(self.lat_max, d)
            if not r[0]:
                self._inc("sc_job_failed")
                if self.ctx is not None and self.ctx.stats["sc_job_failed"] <= 5: self._log(f"SECONDCORE {self.name}: a job failed there, done here instead: {str(r[1])[-300:]}")
            return (bool(r[0]), r[1])
        if self.dead is not None: self.open.pop(i, None); return (False, self.dead)
        if o is None: return (False, "unknown job")
        if max_s is not None and i not in self.begun and now - o[0] > max_s:
            self.open.pop(i, None); self._inc("sc_late"); self.q.put((0, 0, "drop", (i,))); return (False, "not begun")
        o[1] = now; return None
    def tick(self, now):
        """once per loop: jobs nobody asks for any more are taken back, answers to them dropped"""
        dt = min(1.0, max(0.0, now - self.t_tick)); self.t_tick = now   # s8t511: the brain's own loops count (a PC that slept or a brain that stood is no silence of the helper)
        if self.heard or not self.open: self.heard = False; self.quiet = 0.0
        elif self.ready():
            self.quiet += dt
            if self.quiet > HANG_S: self.kill(f"no sign of life for {HANG_S:.0f} s with {len(self.open)} jobs waiting")
        if not self.open and not self.res: return
        for i, o in list(self.open.items()):
            if now - o[1] > DROP_S: self.open.pop(i, None); self._inc("sc_dropped"); self.q.put((0, 0, "drop", (i,)))
        for i in list(self.res):   # (filled by the reader thread)
            if i not in self.open: self.res.pop(i, None)
        for i in list(self.begun):
            if i not in self.open: self.begun.discard(i)
    # ---- map copies
    def sync(self, key, obj, names=None, skip=NOT_SENT, each=(), full=False):
        """what changed in obj's tables since the last call -> sent as one message. Large byte tables are compared by checksum every CRC_EVERY_S (a map changed in place), cell maps with a
        change count (vnav.GridV) and the small tables 'each' every time"""
        now = time.time(); S = self.sent.setdefault(key, {}); out = {}; full = full or now - S.get("_t", -1e9) >= CRC_EVERY_S
        if full: S["_t"] = now
        for n in (names if names is not None else [n for n in obj.__dict__ if n not in skip]):
            v = v0 = getattr(obj, n, None); t = type(v)
            if n in each: s = pickle.dumps(v, 5); v = (t(v) if v is not None else None) if S.get(n) != s else None
            elif v is None or t in (int, float, str, bool): s = (t, v)
            elif hasattr(v, "v") and isinstance(v, bytearray): s = (id(v), v.v); v = bytes(v) if S.get(n) != s else None
            elif isinstance(v, (bytes, bytearray)):
                o = S.get(n)
                if not full and o is not None and o[0] == id(v) and o[1] == len(v): continue
                s = (id(v), len(v), zlib.crc32(v)); v = bytes(v) if o != s else None
            elif isinstance(v, array.array):
                o = S.get(n)
                if not full and o is not None and o[0] == id(v) and o[1] == len(v): continue
                s = (id(v), len(v), zlib.crc32(v)); v = v[:] if o != s else None
            elif t in (list, tuple, dict, set, frozenset): s = (id(v), len(v)); v = t(v) if S.get(n) != s else None
            else: continue
            if S.get(n) == s: continue
            S[n] = s; out[n] = v; self.keep[(key, n)] = v0   # (the object is held: its id must not be given to another one)
        if out: self.q.put((0, 0, "sync", (key, out)))
        return out


class SecondCore:
    """started first thing (the helpers load numpy / scipy while the brain waits for the game), given the maps later (attach)"""
    nre = 0; back = None   # s8t511 HELPERLIFE: helpers started again so far; (route search that came back to the brain, when)
    def __init__(self, ctx, here, vn=None, nav=None):
        self.ctx = ctx; self.vn = self.nav = None; self.t = time.time(); self.pf = {}; self.cf = {}; self.got = {"field": {}, "coarse": {}}; self.adj = None
        self.rs = [Helper(here, "routes", ctx) for _ in range(2 if (os.cpu_count() or 1) >= ROUTES2_CORES else 1)]; self.f = Helper(here, "fields", ctx); self.hs = self.rs + [self.f]
        if vn is not None or nav is not None: self.attach(vn, nav)
    def attach(self, vn, nav):
        self.vn = vn; self.nav = nav
        if vn is not None: vn.rc = self
        else:
            for h in self.rs: h.stop()
            self.rs = []
        if nav is not None: nav.helper = self
        else: self.f.stop(); self.f = None
        self.hs = self.rs + ([self.f] if self.f is not None else [])
    def ready(self): return any(h.ready() for h in self.rs)
    def ready_f(self): return self.f is not None and self.f.ready()
    def lost_f(self): return self.f is None or self.f.dead is not None
    def stop(self):
        for h in self.hs: h.stop()
    def coming(self, now): return any(h.again and not h.up and h.dead is None and now - h.t0 < RESTART_WAIT_S for h in self.rs)
    def _again(self, h):
        """s8t511 HELPERLIFE: a new process for helper h that broke off (its job numbers go on: an old number is never a new job); the maps are sent anew with the first job"""
        self.nre += 1; n = Helper(h.here, h.name, self.ctx, h.n, True); self.ctx.inc("sc_restart")
        if h is self.f: self.f = n; self.adj = None
        else: self.rs[self.rs.index(h)] = n
        self.hs[self.hs.index(h)] = n
    def tick(self, now):
        for st, kind in ((self.cf, "coarse"), (self.pf, "field")):   # maps that are there are kept although nobody asked in this loop (they are asked for again later)
            for k, i in list(st.items()):
                if i and i in self.f.res:
                    r = self.f.take(i); g = self.got[kind]
                    if r[0]:
                        st.pop(k, None); g[k] = r[1]
                        while len(g) > (64 if kind == "coarse" else 6): g.pop(next(iter(g)))
                    else: st[k] = 0   # this one is made here
        for h in list(self.hs):
            h.tick(now)
            if h.dead is not None and not h.__dict__.get("told"):
                h.told = True; self.ctx.inc("sc_dead"); re_ = h.up and h.dead != "stopped" and self.nre < RESTART_MAX
                self.ctx.log(f"SECONDCORE {h.name}: ended ({h.dead}) - " + (f"started again ({self.nre + 1} of {RESTART_MAX})" if re_ else "the brain does its jobs itself from here on"))
                if re_: self._again(h)
            elif h.up and not h.__dict__.get("told_up"): h.told_up = True; self.ctx.log(f"SECONDCORE {h.name}: ready {h.t_up - h.t0:.1f} s after its start ({h.info})")
        if now - self.__dict__.get("ts", self.t) >= STAT_S:
            self.ts = now
            for h in self.hs:
                if h.done: self.ctx.log(f"SECONDCORE {h.name}: {h.done} jobs in {STAT_S:.0f} s, {h.busy_ms / h.done:.0f} ms of work each, answer after {1000 * h.lat / h.done:.0f} ms (longest {1000 * h.lat_max:.0f})"); h.done = 0; h.busy_ms = h.lat = h.lat_max = 0.0
    # ---- vehicle routes
    def route(self, vn, j):
        """vnav.step for a job that can go to the helper: True = finished, False = not yet, None = do it here"""
        i = j.get("rid"); h = j.get("rh")
        if i is None:
            h = min((h for h in self.rs if h.ready()), key=lambda h: len(h.open), default=None)
            if h is None and j["n"] == 0 and self.coming(time.time()): return False   # s8t511: a new helper is starting
            ex = j["extra"]; d = getattr(ex, "d", None)
            if h is None or j["n"] or j.get("sm") is not None or (ex is not None and d is None):
                j["loc"] = True
                if h is not None: self.ctx.inc("sc_route_here")
                return None
            h.sync("vn", vn, each=EACH_TIME + (("ev", "passes") if j.get("wc") is not None else ()))
            if self.nav is not None: h.sync("nav", self.nav, names=("w", "h", "x0", "z0", "wet", "water"))
            so = j.get("solid"); self.ctx.inc("sc_routes")
            j["rh"] = h; j["rid"] = h.put("route", 3 if j.get("low") else 1 if j["cap"] < 60000 else 1.5 if FASTROUTE and (j["h0"] or 0.0) <= NEAR_CELLS else 2, dict(ford=j.get("ford"), hill=j.get("hill"), far_s=j.get("far_s"), s=j["s"], g=j["g"], gp=j["gp"], gxz=j["gxz"], cap=j["cap"] * FAR_CAP if FASTROUTE and j["cap"] == 60000 else j["cap"], h0=j["h0"], solid=None if so is None else frozenset(so), ring=j["ring"], start_xz=j["start_xz"], goal_xz=j["goal_xz"], dyn=j["dyn"], amph=j.get("wc") is not None, ex=d))
            return False
        now = time.time(); b_ = self.back; a = h.take(i, JOB_MAX_S if b_ is None or b_[0].get("done") or now - b_[1] > JOB_MAX_S else None)   # s8t511: one search at a time comes back
        if a is None: return False
        if not a[0] and h.dead is not None and j.get("lives", 0) + 1 < JOB_LIVES:   # s8t511: its helper ended: to the other one / the new one
            j["lives"] = j.get("lives", 0) + 1; j["rid"] = j["rh"] = None; self.ctx.inc("sc_route_again"); return False
        if not a[0]:
            if a[1] == "not begun": self.back = (j, now)
            j["loc"] = True; j["rid"] = None; self.ctx.inc("sc_route_back"); return None
        path, why, n, best, st = a[1]; j.update(path=path, why=why, n=n, done=True); self.ctx.inc("sc_route_ok")
        if best is not None: j["best"] = best
        if st and isinstance(j.get("solid"), set): j["solid"].update(st)
        return True
    # ---- walking maps
    def _nav(self):
        n = self.nav; n._build_mask(); n._build_pen(); self.f.sync("nav", n, names=("w", "h", "x0", "z0", "_mask", "_moves", "grid", "water", "links", "_pen", "swim"), full=True)
    def field(self, seeds, cost, swim, bad, strict, top):
        """generator: the walking-cost map from the cells 'seeds' -> array('H'), or None = do it here. cost = the price of entering a cell (None: the map's own wall penalty), swim = deep water
        costs its own (nav.CLEAN_SWIM), bad = links not to use (None: no links at all), strict = no link into a closed cell, top = costs over it count as 'top' (True) or as no way (False)"""
        if not self.ready_f(): return None
        self._nav(); i = self.f.put("field", 3, seeds, cost, swim, bad, strict, top); self.ctx.inc("sc_fields")
        while True:
            yield WAIT
            a = self.f.take(i)
            if a is None: continue
            if not a[0]: return None
            r = array.array("H"); r.frombytes(a[1]); return r
    def ask(self, store, k, kind, *a):
        """a map asked for again and again until it is there: the answer, False = not yet, None = do it here"""
        if not self.ready_f(): return None
        r = self.got[kind].pop(k, None)
        if r is not None: return r
        i = store.get(k)
        if i is None or (i and i not in self.f.open):   # (not asked for DROP_S: it was taken back)
            if kind == "field": self._nav()
            store[k] = self.f.put(kind, 2 if kind == "field" else 1, *a); self.ctx.inc("sc_" + kind); return False
        if i == 0: return None
        r = self.f.take(i)
        if r is None: return False
        if not r[0]: store[k] = 0; return None   # this one is made here
        store.pop(k, None); return r[1]
    def point(self, k):
        """nav.point_field"""
        r = self.ask(self.pf, k, "field", [k], None, False, None, True, False)
        if r is None or r is False: return r
        f = array.array("H"); f.frombytes(r); return f
    def _adj(self):
        n = self.nav; key = (id(n._cadj), len(n._cadj), getattr(n, "grid_ver", 0))
        if self.adj != key: self.adj = key; self.f.q.put((0, 0, "sync", ("adj", list(n._cadj)))); self.cf.clear(); self.got["coarse"].clear()
    def coarse(self, s):
        """nav.coarse_field: (costs, predecessors) over the block graph from node s"""
        if self.ready_f(): self._adj()
        return self.ask(self.cf, s, "coarse", s)
    def gate(self, s, block, goals, cap):
        """s8t490 cmdfront.gate_search in the helper -> job number, None = do it here"""
        if not self.ready_f(): return None
        self._adj(); self.ctx.inc("sc_gate"); return self.f.put("gate", 2, s, block, goals, cap)
    def gate_take(self, i):
        """-> the ways, None = not there yet, False = do it here"""
        if self.f is None: return False
        a = self.f.take(i); return None if a is None else a[1] if a[0] else False


# ================================================================ in the helper
class Graph:
    """the walking map's moves and links for scipy: one entry per move and per link direction; the prices are put in per job"""
    def __init__(self, nav, np):
        self.np = np; N = nav.w * nav.h; mk = np.frombuffer(nav._mask, dtype=np.uint8); L = [(a, b, c, i) for i, l in enumerate(nav.links or ()) for a, b, c in ((l[0], l[1], l[2]), (l[1], l[0], l[2])) if 0 <= a < N and 0 <= b < N and c > 0]
        if any(l[2] <= 0 for l in (nav.links or ())): raise ValueError("a link without a price")
        n = np.zeros(N, dtype=np.int32)   # moves per cell; then every move is written straight to its place (no sorting: Hastings has 15 million of them, the peak was 830 MB)
        for bit, off, c in nav._moves: n += (mk & bit) != 0
        la = np.array([l[0] for l in L], dtype=np.int64); np.add.at(n, la, 1); self.ptr = np.zeros(N + 1, dtype=np.int32); np.cumsum(n, out=self.ptr[1:]); at = self.ptr[:-1].copy(); m = int(self.ptr[-1])
        self.ix = np.empty(m, dtype=np.int32); self.c = np.empty(m, dtype=np.float32)
        for bit, off, c in nav._moves: s = np.flatnonzero(mk & bit); p = at[s]; self.ix[p] = s + off; self.c[p] = c; at[s] += 1
        lk = []
        for a, b, c, i in L: p = int(at[a]); at[a] += 1; self.ix[p] = b; self.c[p] = c; lk.append(p)
        self.lk = np.array(lk, dtype=np.int64); self.li = np.array([l[3] for l in L], dtype=np.int64); self.N = N
        self.lc = np.array([_lc(i, nav.links[i], b) for a, b, c, i in L], dtype=np.int64)   # s8t510 ONEWAY: he walks b -> a
        self.g = np.frombuffer(nav.grid, dtype=np.uint8); self.wat = np.frombuffer(nav.water, dtype=np.uint8) if nav.water is not None else None; self.swim = float(getattr(nav, "swim", 3))   # s8t506 BRIDGECOST
    def run(self, seeds, cost, swim, bad, strict, top):
        from scipy.sparse import csr_matrix
        from scipy.sparse.csgraph import dijkstra
        np = self.np; pr = np.frombuffer(cost, dtype=np.uint8); M = len(self.ix); w = np.empty(M, dtype=np.float64)
        for i in range(0, M, 1 << 20):   # in pieces: no second and third table of that size
            ix = self.ix[i:i + (1 << 20)]; c = self.c[i:i + (1 << 20)]; q = c + pr[ix]
            if swim and self.wat is not None: q = np.where(self.wat[ix] != 0, c * self.swim, q)
            w[i:i + (1 << 20)] = q
        l = self.lk; lw = self.c[l].astype(np.float64)
        if bad is None: lw[:] = np.inf
        else:
            if bad: q = np.fromiter(bad, dtype=np.int64); lw[np.isin(self.li, q) | np.isin(self.lc, q)] = np.inf
            if strict: lw[self.g[self.ix[l]] != 0] = np.inf
        w[l] = lw; G = csr_matrix((w, self.ix, self.ptr), shape=(self.N, self.N))
        d = dijkstra(G, directed=True, indices=np.asarray(sorted(seeds)), min_only=True, limit=np.inf if top else float(INF - 1))
        return np.where(np.isinf(d), INF, np.minimum(d, INF - 1)).astype(np.uint16).tobytes()
def field_py(nav, seeds, cost, swim, bad, strict, top, beat=None):
    """the same without scipy (nav._clean_gen's search)"""
    import heapq; sw = getattr(nav, "swim", 3)   # s8t506 BRIDGECOST
    w, h, g, mk, mv, wat = nav.w, nav.h, nav.grid, nav._mask, nav._moves, nav.water if swim else None; d = array.array("I", [0xFFFFFFFF]) * (w * h); pq = [(0, k) for k in seeds]; adj = {}; pop, push = heapq.heappop, heapq.heappush
    if bad is not None:
        for i, l in enumerate(nav.links or ()):
            if i not in bad:
                for a, b in ((l[0], l[1]), (l[1], l[0])):
                    if not (strict and g[b]) and _lc(i, l, b) not in bad: adj.setdefault(a, []).append((b, l[2]))
    for k in seeds: d[k] = 0
    heapq.heapify(pq); lim = 0xFFFFFFFF if top else INF; n_ = 0
    while pq:
        dd, k = pop(pq); n_ += 1
        if beat is not None and not n_ & 65535: beat()   # s8t511
        if dd > d[k]: continue
        m_ = mk[k]
        for bit, off, c in mv:
            if m_ & bit:
                m = k + off; nd = dd + (c * sw if wat is not None and wat[m] else c + cost[m])
                if nd < d[m] and nd < lim: d[m] = nd; push(pq, (nd, m))
        for m, c in adj.get(k, ()):
            nd = dd + c
            if nd < d[m] and nd < lim: d[m] = nd; push(pq, (nd, m))
    return array.array("H", [INF if v == 0xFFFFFFFF else (v if v < INF - 1 else INF - 1) for v in d]).tobytes()


class Work:
    def __init__(self, name):
        self.name = name; self.vn = self.nav = self.adj = self.gr = None; self.drop = set(); self.np = None; self.cur = None; self.beat = lambda: None
        from brainlib import vnav as V, nav as N
        self.V, self.N = V, N; V.SMOOTH_SLICE_S, V.SMOOTH_MAX_S = 0.25, 1.0   # smoothing is not cut short here (the brain's limit 0.3 s keeps its loop short)
        if name == "fields":
            try:
                import numpy, scipy.sparse, scipy.sparse.csgraph; self.np = numpy
            except Exception: self.np = None
    def sync(self, key, d):
        if key == "adj": self.adj = d; return
        o = getattr(self, key)
        if o is None:
            C = self.V.VNav if key == "vn" else self.N.Nav; C = _fastnav(C) if key == "vn" else C; o = C.__new__(C)
            if key == "vn": o.rc = None; o.wetf = self.nav.is_wet if self.nav is not None else None
            elif self.vn is not None: self.vn.wetf = o.is_wet
            setattr(self, key, o)
        o.__dict__.update(d)
        if key == "nav" and any(n in d for n in ("_mask", "links", "grid", "water")): self.gr = None
    def route(self, p):
        vn = self.vn; st = None; so = p["solid"]
        if _has(p["ex"], "steep"): st = set(); ex = cost_of(p["ex"], vn, st); st.update(so or ()); so = st
        else: ex = cost_of(p["ex"], vn)
        import heapq as _h
        j = dict(ford=p.get("ford"), far_s=p.get("far_s"), s=p["s"], g=p["g"], gp=p["gp"], gxz=p["gxz"], open=[(0.0, p["s"])], cost={p["s"]: 0.0}, prev={}, extra=ex, n=0, cap=p["cap"], done=False, path=None, why=None, wc=vn.wetc if p["amph"] else None, h0=p["h0"],
                 solid=so, ring=p["ring"], start_xz=p["start_xz"], goal_xz=p["goal_xz"], dyn=p["dyn"], dyn_cost=True, expo=expo_of(p["ex"]), hill=p.get("hill"))
        if CROUTE:   # s8t513: the search itself in C (brainlib/croute.py), the same route; the loop below then only finishes it
            from brainlib import croute
            if croute.search(vn, j, getattr(self, "beat", None), lambda: self.cur in self.drop, p["ex"], BEAT_CELLS) is None: return None, "dropped", j["n"], None, st
        while not vn.step(j, BEAT_CELLS):   # s8t511: in pieces - a sign of life, and an end when nobody asks for it any more
            self.beat()
            if self.cur in self.drop: return None, "dropped", j["n"], None, st
        return j["path"], j["why"], j["n"], j.get("best"), st
    def field(self, seeds, cost, swim, bad, strict, top):
        n = self.nav; cost = n._pen if cost is None else cost; seeds = [k for k in seeds if not n.grid[k]] if strict else seeds
        if not seeds: return array.array("H", [INF]).tobytes() * (n.w * n.h)
        if self.np is not None:
            try:
                if self.gr is None: self.gr = Graph(n, self.np)
                return self.gr.run(seeds, cost, swim, bad, strict, top)
            except ValueError: pass
        return field_py(n, seeds, cost, swim, bad, strict, top, self.beat)
    def gate(self, s, block, goals, cap):
        from brainlib.cmdfront import gate_now
        return gate_now(self.adj, s, block, goals, cap)
    def coarse(self, s):
        import heapq
        adj = self.adj; nn = len(adj); f = array.array("H", [INF]) * nn; pv = array.array("i", [-1]) * nn; f[s] = 0; pq = [(0, s)]   # = nav.coarse_field
        while pq:
            d, c = heapq.heappop(pq)
            if d > f[c]: continue
            for m, cc in adj[c]:
                nd = d + cc
                if nd < f[m] and nd < INF: f[m] = nd; pv[m] = c; heapq.heappush(pq, (nd, m))
        return f, pv
def expo_of(d):
    """s8t489: the (bytes, quantum) of the sight prices inside a cost descriptor, None without"""
    if not isinstance(d, tuple) or not d: return None
    if d[0] == "expo": return d[1], d[2]
    return next((r for r in (expo_of(x) for x in d[1:] if isinstance(x, tuple)) if r is not None), None)
def _has(d, k): return isinstance(d, tuple) and (bool(d) and d[0] == k or any(_has(x, k) for x in d[1:] if isinstance(x, tuple)))


def main(name):
    import itertools
    # the pipes are moved off the standard handles and everything is loaded BEFORE the reading thread starts: while a thread waits in a read on the standard input, Windows stops any library that looks at
    # that handle when it is loaded (scipy's: the helper hung at its start for good) [V]
    rd, wr = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb"); nul = os.open(os.devnull, os.O_RDWR); os.dup2(nul, 0); os.dup2(nul, 1); sys.stdout = open(os.devnull, "w"); here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != os.path.dirname(os.path.abspath(__file__))]; sys.path.insert(0, here); sys.path.append(os.path.join(here, "pylib"))   # (pylib last, as in the brain: it never stands in for the standard library)
    q = queue.PriorityQueue(); W = [None]; nr = itertools.count()
    def read():
        try:
            while True:
                h = rd.read(4)
                if len(h) < 4: break
                m = pickle.loads(rd.read(struct.unpack("<I", h)[0]))
                if m[2] == "drop" and W[0] is not None: W[0].drop.add(m[3][0])
                else: q.put((m[0], next(nr), m))
        finally: os._exit(0)   # the brain is gone
    def say(m): b = pickle.dumps(m, 5); wr.write(struct.pack("<I", len(b))); wr.write(b); wr.flush()
    try:   # s8t502: not on the slow cores (facts in brainlib/fastcore.py)
        from brainlib import fastcore, switches
        if switches.flag("fastcore", True): fastcore.full_speed()
    except Exception: pass
    t0 = time.perf_counter(); from brainlib.secondcore import Work as W_
    w = W[0] = W_(name); threading.Thread(target=read, daemon=True).start(); say(("up", f"Python {sys.version.split()[0]}{', scipy' if w.np is not None else ', no scipy' if name == 'fields' else ''}, {time.perf_counter() - t0:.1f} s to load"))
    tb = [0.0]
    def beat():
        if time.perf_counter() - tb[0] >= BEAT_S: tb[0] = time.perf_counter(); say(("at", w.cur))
    w.beat = beat
    while True:
        _p, _n, (prio, i, kind, a) = q.get()
        if kind == "sync": w.sync(*a); continue
        if kind == "drop" or i in w.drop: w.drop.discard(i); continue
        w.cur = i; t = tb[0] = time.perf_counter(); say(("at", i))
        try: r = (i, True, getattr(w, kind)(*a), (time.perf_counter() - t) * 1000.0)
        except Exception: import traceback; r = (i, False, traceback.format_exc(), (time.perf_counter() - t) * 1000.0)
        w.drop.discard(i); say(r)
if __name__ == "__main__": main(sys.argv[1] if len(sys.argv) > 1 else "routes")
