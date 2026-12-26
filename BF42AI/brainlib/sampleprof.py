"""s8t506 SAMPLEPROF: where the brain spends its time in a running round, without slowing it down (cProfile makes it 3x slower and shifts the shares).
A second thread looks at the main thread's stack every DT_S and counts functions: 'incl' = the function or something it called, 'self' = that very line. Every OUT_S and at the end -> bf42sample.txt
(shares of all samples; the wait for the game's next packet is one of them). The looker needs Python's lock: with the normal 5 ms switch interval it got it mostly while the brain sent or waited for a packet, so 'send'
stood at 30 % although it takes 0 ms a loop [V Goodwood 02:45] -> the interval is set to SWITCH_S while it is on. Switch sampleprof (0 = off, the normal state)."""
import collections, os, sys, threading, time
DT_S, OUT_S, TOP, SWITCH_S = 0.005, 60.0, 90, 0.0001


class Sampler(threading.Thread):
    def __init__(self, main, path):
        super().__init__(daemon=True, name="sampleprof"); self.main = main; self.path = path; self.n = 0; self.incl = collections.Counter(); self.leaf = collections.Counter(); self.t_out = time.time() + OUT_S
    def look(self, f):
        """one stack: f = the innermost frame"""
        self.n += 1; c = f.f_code; self.leaf[(c.co_filename, c.co_name, f.f_lineno)] += 1; seen = set()
        while f is not None: seen.add(f.f_code); f = f.f_back
        for c in seen: self.incl[(c.co_filename, c.co_name, c.co_firstlineno)] += 1
    def text(self):
        n = max(1, self.n); s = lambda k: f"{os.path.basename(k[0])}:{k[2]} {k[1]}"; own = collections.Counter()
        for (f, name, _), v in self.leaf.items(): own[(f, name, "-")] += v
        return "\n".join([f"{self.n} samples, one every {1000 * DT_S:.0f} ms", "-- incl %"] + [f"{100.0 * v / n:5.1f} {s(k)}" for k, v in self.incl.most_common(TOP)] + ["-- self % by function"] + [f"{100.0 * v / n:5.2f} {s(k)}" for k, v in own.most_common(TOP)] + ["-- self % by line"] + [f"{100.0 * v / n:5.1f} {s(k)}" for k, v in self.leaf.most_common(TOP)]) + "\n"
    def run(self):
        while True:
            time.sleep(DT_S); f = sys._current_frames().get(self.main)
            if f is not None: self.look(f)
            del f
            if time.time() >= self.t_out:
                self.t_out = time.time() + OUT_S
                try: open(self.path, "w").write(self.text())
                except OSError: pass


def start(path):
    sys.setswitchinterval(SWITCH_S); s = Sampler(threading.get_ident(), path); s.start(); return s
