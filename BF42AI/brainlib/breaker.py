"""s8t339 CIRCUIT BREAKER (USER 2026-12-04, item 3: a subsystem that keeps crashing is switched off, written to audit_report.txt, and retried after an
update or a map rebuild).
FACT [V bf42brain.py]: every optional subsystem runs inside 'try ... except Exception: ctx.inc("<name>_exc")' and logs only its first few
exceptions; a subsystem that throws every tick keeps its cost (and any half-done state change before the throw) all game long, unseen.
RULE [D] (switch breaker): the brain registers its optional subsystems (counter, object, method, label). Every second the counters are read; a counter
that rises by BREAK_N or more within BREAK_WIN_S trips its breaker: the method is replaced by a no-op for the rest of this brain (BREAKER log line,
ctx 'breaker_trip'). Maps/<key>/breaker.json keeps the trips per build fingerprint (bf42brain.py + brainlib sizes / times + the map build's gen /
sources / fast_done / slow_done from build.json - second review: not its mtime, which the unfinished background build changes at every start): a
subsystem that tripped in START_OFF_N brains in a row with the same fingerprint starts switched off; every RETRY_EVERY-th start it runs again (a
trip puts it back). A new fingerprint (an update, a map rebuild) clears the record. Core movement / round code is never registered."""
import os, json, time, glob

BREAK_N, BREAK_WIN_S = 20, 60.0      # [D]
START_OFF_N, RETRY_EVERY = 2, 4      # [D]


def _build_sig(lvl):
    """second review s8t339: the map part of the fingerprint = what marks a rebuild in build.json (gen, the source archives, fast_done / slow_done) -
    not its mtime: the brain's own background build re-saves build.json at every start until the map's SLOW stage completes, which wiped the
    breaker record and every switch trial at each start on such a map"""
    p = os.path.join(lvl, "build.json") if lvl else None
    if not p or not os.path.exists(p): return "0"
    import zlib
    for _ in range(3):   # the background build may be writing it right now
        try:
            j = json.load(open(p))
            s = json.dumps([j.get("gen"), j.get("sources"), bool(j.get("fast_done")), bool(j.get("slow_done"))], sort_keys=True)
            return "%08x" % (zlib.crc32(s.encode()) & 0xffffffff)
        except (OSError, ValueError, AttributeError): time.sleep(0.2)
    return "?"


def fingerprint(here, lvl=None):
    try:
        fs = [os.path.join(here, "bf42brain.py")] + glob.glob(os.path.join(here, "brainlib", "*.py"))
        s = sum(os.path.getsize(f) for f in fs); t = max(int(os.path.getmtime(f)) for f in fs)
        return f"{s}-{t}-{_build_sig(lvl)}"
    except OSError: return "?"


class Breaker:
    def __init__(self, ctx, here, lvl, log=None):
        self.ctx = ctx; self.log = log or ctx.log; self.lvl = lvl; self.path = os.path.join(lvl, "breaker.json") if lvl else None
        self.fp = fingerprint(here, lvl); self.reg = {}; self.hist = {}; self.tripped = {}; self.t = 0.0; self.start_off = set()
        try: d = json.load(open(self.path)) if self.path else {}
        except (OSError, ValueError): d = {}
        if not isinstance(d, dict) or d.get("fp") != self.fp:
            if isinstance(d, dict) and d.get("trip"): self.log(f"BREAKER new build fingerprint ({d.get('fp')} -> {self.fp}): the old trips are cleared - every subsystem runs")
            d = {"fp": self.fp, "starts": 0, "trip": {}}
        d["starts"] = d.get("starts", 0) + 1; self.d = d
        for k, r in d["trip"].items():
            if r.get("row", 0) >= START_OFF_N and d["starts"] % RETRY_EVERY != 0: self.start_off.add(k)
        self._save()

    NOOP = object()

    def add(self, counter, obj, attr, label, off_value=NOOP):
        """register a subsystem: obj.attr is replaced by a no-op (or off_value, e.g. None for an optional helper object) when counter trips;
        switched off at once when the record says so. With an off_value the attribute may not exist yet (a helper made later, e.g.
        kitsel.gtq): switching it off sets the off_value, which the owner reads as 'not wanted' and never builds it"""
        if obj is None: return
        if off_value is Breaker.NOOP and (not hasattr(obj, attr) or getattr(obj, attr) is None): return
        self.reg[counter] = (obj, attr, label, off_value)
        if counter in self.start_off: self._off(counter, "start", f"tripped in {self.d['trip'][counter].get('row')} brains in a row with this build")

    def _off(self, counter, why, detail):
        obj, attr, label, ov = self.reg[counter]
        if counter in self.tripped: return
        try: orig = getattr(obj, attr, None); setattr(obj, attr, (lambda *a, **k: None) if ov is Breaker.NOOP else ov); self.tripped[counter] = (orig, why, time.time())
        except Exception as e: self.log(f"BREAKER could not switch off {label} {e!r}"); return
        self.ctx.inc("breaker_trip" if why != "start" else "breaker_start_off")
        self.log(f"BREAKER {label} switched OFF ({counter}: {detail}) - the rest of the brain runs without it; see audit_report.txt")

    def tick(self, now):
        if now - self.t < 1.0 or not self.reg: return
        self.t = now; st = self.ctx.stats
        for c in self.reg:
            if c in self.tripped: continue
            n = st.get(c, 0); h = self.hist.setdefault(c, [])
            h.append((now, n)); h[:] = [q for q in h if now - q[0] <= BREAK_WIN_S]
            if h and n - h[0][1] >= BREAK_N:
                self._off(c, "trip", f"{n - h[0][1]} exceptions in {now - h[0][0]:.0f} s")
                r = self.d["trip"].setdefault(c, {"row": 0, "n": 0}); r["n"] += 1; r["brain"] = self.d["starts"]; r["label"] = self.reg[c][2]; self._save()

    def stop(self):
        """brain end: a subsystem that ran this whole brain without tripping clears its row; a tripped one adds one"""
        for c, r in self.d["trip"].items():
            if c in self.tripped and self.tripped[c][1] == "trip": r["row"] = r.get("row", 0) + 1
            elif c not in self.tripped and c in self.reg: r["row"] = 0
        self._save()

    def _save(self):
        if not self.path: return
        try:
            tmp = self.path + ".tmp"; json.dump(self.d, open(tmp, "w"), indent=1); os.replace(tmp, self.path)
        except OSError: pass

    def unresolved(self):
        return [f"{self.reg[c][2] if c in self.reg else c} switched off ({w}) - {self.ctx.stats.get(c, 0)} exceptions" for c, (o, w, t) in self.tripped.items()]

    def report(self):
        L = [f"Circuit breaker (brainlib/breaker.py): {len(self.reg)} subsystems watched, start {self.d.get('starts')} with this build"]
        if not self.tripped and not self.d["trip"]: L.append("  no subsystem tripped"); return L
        for c, (o, w, t) in self.tripped.items(): L.append(f"  OFF in this brain: {self.reg[c][2] if c in self.reg else c} ({'started off: tripped in earlier brains' if w == 'start' else 'tripped'}; counter {c} = {self.ctx.stats.get(c, 0)})")
        for c, r in self.d["trip"].items(): L.append(f"  record {r.get('label', c)}: {r.get('n', 0)} trips, {r.get('row', 0)} brains in a row")
        L.append(f"  a new install / map rebuild clears the record; a switched-off subsystem is retried every {RETRY_EVERY}th start (switch breaker 0 = never switch off)")
        return L
