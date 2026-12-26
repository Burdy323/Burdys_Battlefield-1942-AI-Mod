"""s8t498 GCPAUSE: Python's memory cleaner may not stop the brain for a tenth of a second.

FACTS [V 2026-12-22, bundled Python 3.14.11]: the brain's loaded map data are millions of objects that never go away. The cleaner walks through ALL of
them again and again; with 4.5 million objects a bench stood still for up to 246 ms, 11 times over 20 ms in 6 s. Every bot stands still meanwhile. The
rounds' unexplained 'SLOWCALL gun_tick 118-143 ms bot None' (7-51 a round, whichever function happens to run) have that length [U until measured: that is
what the GCPAUSE lines are for].
RULE [D]: when the loop starts the loaded data are set aside (gc.freeze: 'these stay'), and again after any pass over GC_AGAIN_S; the cleaner looks at new
objects only, after GC_N0 of them instead of 2000. Same bench: longest pause 5 ms. A brain lives for one map, so nothing piles up over maps.
Every pass is timed: counters gc_n / gc_ms / gc_slow (over GC_LOG_S), log GCPAUSE. Switch gcfreeze (0 = Python's own way, still timed)."""
import gc, time

try:
    from . import switches as _sw; GC_ON = _sw.flag("gcfreeze", True)
except Exception: GC_ON = True
GC_N0, GC_AGAIN_S, GC_LOG_S, GC_LOG_N = 20000, 0.03, 0.05, 20   # [D]


class GcPause:
    def __init__(self, ctx):
        self.ctx = ctx; self.t = None; self.n = 0; self.ms = 0.0; self.slow = []; self.logged = 0; self.last = 0
        gc.callbacks.append(self._cb)
    def _cb(self, phase, info):
        """called by Python in the middle of anything: only notes numbers, tick() does the rest"""
        if phase == "start": self.t = time.perf_counter(); return
        if self.t is None: return
        d = time.perf_counter() - self.t; self.t = None; self.n += 1; self.ms += 1000.0 * d
        if d > GC_AGAIN_S: self.slow.append((d, info.get("generation")))
    def start(self):
        t = time.perf_counter()
        if not GC_ON: self.ctx.log(f"GCPAUSE off (switch gcfreeze 0): {len(gc.get_objects())} objects walked by every full pass"); return
        gc.collect(); gc.freeze(); gc.set_threshold(GC_N0, 10, 10); self.slow.clear()
        self.ctx.log(f"GCPAUSE {gc.get_freeze_count()} objects of the loaded data set aside in {1000.0 * (time.perf_counter() - t):.0f} ms - the memory cleaner looks at new ones only")
    def tick(self):
        c = self.ctx
        if self.n != self.last: c.stats["gc_n"] = self.n; c.stats["gc_ms"] = int(self.ms); self.last = self.n
        if not self.slow: return
        L, self.slow = self.slow, []
        if GC_ON: gc.freeze()   # what lived through a long pass stays: out of the next one
        for d, g in L:
            if d < GC_LOG_S: continue
            c.inc("gc_slow")
            if self.logged < GC_LOG_N: self.logged += 1; c.log(f"GCPAUSE the memory cleaner took {1000.0 * d:.0f} ms (generation {g})" + (f" - {gc.get_freeze_count()} objects set aside now" if GC_ON else ""))
    def close(self):
        if self._cb in gc.callbacks: gc.callbacks.remove(self._cb)
