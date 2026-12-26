"""s8t498 LOGTHREAD: bf42brain.log is written by a thread of its own; the brain's loop only hands the text over.
FACTS [V Battle of Hue server round 12-22 03:41:20]: 'SLOW loop 8.18 s ... flush 8.16', 265 of 265 looks in core.log_flush (five more of 0.25-0.60 s in the next minute): the drive was busy with something else and one
write of the log held the loop - every bot stood still for 8 s. Any PC can do that (a drive that wakes up, a virus scan, the page file).
RULE [D] (switch logthread): write() puts the text in a queue, flush() only wakes the thread, sync() waits until all is on the disk (before the log is read, moved or the process ends). 0 = the plain file."""
import atexit, collections, threading, time
try:
    from . import switches as _sw
    LOGTHREAD_ON = _sw.flag("logthread", True)
except Exception: LOGTHREAD_ON = True
SYNC_S = 3.0   # [D] the longest wait of sync()


class LogFile:
    def __init__(self, path, mode="w"):
        self.f = open(path, mode); self.name = path; self.dq = collections.deque(); self.busy = False; self.end = False; self.go = threading.Event(); self.done = threading.Event(); self.slow = 0.0
        self.th = threading.Thread(target=self._run, name="bf42log", daemon=True); self.th.start(); atexit.register(self.sync)
    def write(self, s): self.dq.append(s); return len(s)
    def flush(self): self.go.set()
    def _run(self):
        while True:
            self.go.wait(0.5); self.go.clear()
            while self.dq:
                self.busy = True; t = time.time()
                try: self.f.write("".join([self.dq.popleft() for _ in range(len(self.dq))])); self.f.flush()
                except (OSError, ValueError): pass
                self.slow = max(self.slow, time.time() - t); self.busy = False
            self.done.set()
            if self.end: return
    def sync(self, wait=SYNC_S):
        """-> True when everything handed over so far is written"""
        t = time.time() + wait
        while (self.dq or self.busy) and self.th.is_alive() and time.time() < t: self.done.clear(); self.go.set(); self.done.wait(0.02)
        return not self.dq and not self.busy
    def close(self):
        self.sync(); self.end = True; self.go.set(); self.th.join(SYNC_S); atexit.unregister(self.sync)
        if not self.th.is_alive(): self.f.close()   # (a write that still hangs keeps its file)


def open_log(path, mode="w"): return LogFile(path, mode) if LOGTHREAD_ON else open(path, mode)


def sync(f):
    """the log is read, moved or the process ends: everything on the disk first"""
    (f.sync if isinstance(f, LogFile) else f.flush)()
