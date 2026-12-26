"""s8t498 SLOWSTACK: what the brain was doing in a cycle that took too long.

FACTS [V server rounds 12-22]: SLOWCALL names the outer function of a slow cycle only (crew.step 989 ms at 01:49:22 on Bocage, 191-236 ms on Alpenfestung) - with ~200 functions under it that says little, and a profiler
that is always on costs 2-3 x the time.
RULE [D]: a second thread looks every LOOK_S; when the cycle under way has lasted START_S it notes the main thread's call stack (our own functions, innermost first). A cycle over LOG_S writes
'SLOWSTACK 0.99 s, 17 looks: 12x vehicles.pick:812 < crew.fire_pos < crew.drive | ...'. A normal cycle costs nothing. Switch slowstack (0 = off)."""
import collections, os, sys, threading, time

try:
    from . import switches as _sw; ON = _sw.flag("slowstack", True)
except Exception: ON = True
LOOK_S, START_S, LOG_S, DEPTH, LOG_N = 0.03, 0.08, 0.2, 6, 60


def _own(f):
    p = f.replace("\\", "/").rsplit("BF42AI/", 1); return len(p) == 2 and not p[1].startswith(("python/", "pylib/"))


def stack(fr):
    """the call stack above frame fr -> ((module.function, line), ...) of our own files, innermost first"""
    o = []
    while fr is not None and len(o) < DEPTH:
        c = fr.f_code; f = c.co_filename
        if _own(f) and c.co_name != "w_": o.append((os.path.basename(f)[:-3] + "." + c.co_name, fr.f_lineno))
        fr = fr.f_back
    return tuple(o)


def text(S):
    """the looks S grouped by their functions, most frequent first"""
    g = collections.defaultdict(list)
    for s in S:
        if s: g[tuple(n for n, _ in s)].append(s)
    return " | ".join(f"{len(q)}x {k[0]}:{collections.Counter(s[0][1] for s in q).most_common(1)[0][0]}" + "".join(f" < {n}" for n in k[1:]) for k, q in sorted(g.items(), key=lambda x: -len(x[1]))[:4])


class Watch:
    def __init__(self, ctx):
        self.ctx = ctx; self.t0 = None; self.S = []; self.main = threading.get_ident(); self.stop = False
        threading.Thread(target=self._run, daemon=True, name="slowstack").start()

    def _run(self):
        while not self.stop:
            time.sleep(LOOK_S); t0 = self.t0
            if t0 is None or time.perf_counter() - t0 < START_S: continue
            try: self.S.append(stack(sys._current_frames().get(self.main)))
            except Exception: pass

    def begin(self): self.S = []; self.t0 = time.perf_counter()

    def end(self):
        """the cycle is over: logged when it took more than LOG_S"""
        if self.t0 is None: return
        d = time.perf_counter() - self.t0; self.t0 = None
        if d < LOG_S or not self.S: return
        self.ctx.inc("slowstack")
        if self.ctx.rn("slowstack") <= LOG_N: self.ctx.log(f"SLOWSTACK {d:.2f} s, {len(self.S)} looks: {text(self.S)}")
