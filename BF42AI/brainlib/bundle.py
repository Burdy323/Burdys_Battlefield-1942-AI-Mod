"""s8t339 REPORT BUNDLE (USER 2026-12-04, item 7: problems the mod cannot fix by itself are packed for the player to send in).
RULE [D] (switch bundle): at a round end / the brain stop, when any ledger lists unresolved items (failure ledger: every remedy tried or given up;
circuit breaker: a subsystem switched off; stuck ledger: a spot whose every remedy was tried and reverted; vehicle learner: a template switched OFF),
BF42AI/reports/bundle_<map>_<time>.zip is written (at most one per BUNDLE_GAP_S unless the list changed): README.txt (what is unresolved, what to send),
the map's audit_report.txt and its ledger files (stuck_audit / fail_audit / vehlearn / veh_profile / breaker / sw_trial .json, traps.json, build.json,
map.json; each under FILE_MAX_MB), the end of the brain log of this round (LOG_TAIL_MB) and the end of the newest DLL log. The newest KEEP bundles are
kept. Nothing leaves the computer by itself.
Review s8t339: the log tail is read at once (bf42brain closes the round from the tickets reset hook, BEFORE the round summary rotates bf42brain.log) after
the log buffer is flushed; the zip is deflated in a background thread at a round end (1-3 s in the main loop stalled every bot), in the main thread at
the stop (a daemon thread dies with the brain); it is written as .tmp and renamed, so a cut write leaves no broken zip."""
import os, time, zipfile, glob, threading

BUNDLE_GAP_S, KEEP, LOG_TAIL_MB, FILE_MAX_MB = 1800.0, 5, 6.0, 8.0   # [D]
DLL_NEW_B = 100000
STUB_S = 120.0   # s8t509: a brain that ran less (the seconds after a server restart) writes no bundle - 3 of the 5 kept ones were such stubs
FILES = ("vehaudit.json", "audit_report.txt", "stuck_audit.json", "fail_audit.json", "vehlearn.json", "veh_profile.json", "breaker.json", "sw_trial.json", "traps.json", "build.json", "map.json")


def _tail(path, mb):
    try:
        sz = os.path.getsize(path)
        with open(path, "rb") as fh: fh.seek(max(0, int(sz - mb * 1048576))); return fh.read()
    except OSError: return None


class Bundle:
    def __init__(self, ctx, here, lvl, key, log=None):
        self.ctx, self.here, self.lvl, self.key = ctx, here, lvl, key or "unknown"; self.log = log or ctx.log; self.t = -1e9; self.sources = []; self.info = []; self.last = None; self.t0 = time.time()
        self.th = None

    def add(self, name, fn, info=False):
        """fn() -> list of unresolved lines; info = the auditor's own decisions: listed, but no reason for a bundle"""
        (self.info if info else self.sources).append((name, fn))

    def collect(self, src=None):
        out = []
        for n, fn in self.sources if src is None else src:
            try: L = list(fn() or [])
            except Exception as e: L = [f"(could not read: {e!r})"]
            out += [f"[{n}] {l}" for l in L]
        return out

    def maybe(self, now, why="round"):
        if now - self.t < BUNDLE_GAP_S or time.time() - self.t0 < STUB_S: return None
        U = self.collect()
        if not U: return None
        sig = "\n".join(sorted(U))
        if sig == self.last: return None   # nothing new since the last bundle of this brain
        if why == "stop" and self.th is not None and self.th.is_alive():   # second review: the brain is going - let the round-end zip finish first
            try: self.th.join(20.0)
            except Exception: pass
        if self.th is not None and self.th.is_alive(): self.log("BUNDLE skipped: the last one is still being written"); return None
        self.t = now; self.last = sig
        try:
            fl_ = getattr(self.ctx, "log_flush", None)
            if fl_ is not None: fl_()
            else: self.ctx.logf.flush()
        except Exception: pass
        tail = _tail(os.path.join(self.here, "bf42brain.log"), LOG_TAIL_MB)
        if why == "stop": return self._safe_write(U, why, tail)
        self.th = threading.Thread(target=self._safe_write, args=(U, why, tail), daemon=True); self.th.start(); return True

    def _safe_write(self, U, why, tail):
        try: return self._write(U, why, tail)
        except Exception as e:   # second review: a failed write does not stop the later bundles of this brain (gap / 'nothing new' reset)
            self.t = -1e9; self.last = None
            self.log(f"BUNDLE not written {e!r}"); return None

    def _write(self, U, why, tail):
        d = os.path.join(self.here, "reports"); os.makedirs(d, exist_ok=True)
        fin = os.path.join(d, f"bundle_{self.key}_{time.strftime('%Y%m%d_%H%M%S')}.zip"); tmp = fin + ".tmp"
        R = ["BF42AI report bundle - problems the AI could not fix by itself", f"map {self.key}, written {time.strftime('%Y-%m-%d %H:%M:%S')} at the {why} end", "",
             "Unresolved:"] + [f"  {u}" for u in U] + (["", "Decided by the AI itself:"] + [f"  {u}" for u in self.collect(self.info)] if self.info else []) + ["", "What is inside: the map's audit_report.txt (all ledgers), the ledger files, the end of the brain log of this round and the end of the DLL log.",
             "Send this zip to the mod's developer if you want these looked at. Nothing is sent by itself. The newest %d bundles are kept in BF42AI/reports." % KEEP]
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("README.txt", "\n".join(R) + "\n")
            for f in FILES:
                fp = os.path.join(self.lvl, f) if self.lvl else None
                try:
                    if fp and os.path.isfile(fp) and os.path.getsize(fp) < FILE_MAX_MB * 1048576: z.write(fp, f"map/{f}")
                except OSError: pass
            if tail: z.writestr("bf42brain_tail.log", tail)
            from .roundsum import dll_log   # s8t509: the log that is being written - a server round's lies in server\, the bundles held the game's old one
            q, pre = dll_log(self.here); b = _tail(q, LOG_TAIL_MB) if os.path.isfile(q) else None   # the DLL log's end only (DRVPROBE / census rows reach tens of MB)
            if b: z.writestr(os.path.basename(q), b)
            if len(b or b"") < DLL_NEW_B:   # s8t509 FACT [V w551's bundle]: at the round's end the server had begun a new log (75 lines); the round's own lies packed in logs
                A = [p for p in glob.glob(os.path.join(self.here, "logs", pre + "*.log.gz")) if os.path.getmtime(p) >= self.t0]
                if A:
                    import gzip; from collections import deque
                    p = max(A, key=os.path.getmtime); D = deque(maxlen=int(LOG_TAIL_MB * 16))   # 64 kB pieces
                    try:
                        with gzip.open(p, "rb") as fh:
                            for c in iter(lambda: fh.read(65536), b""): D.append(c)
                    except (OSError, EOFError): pass
                    if D: z.writestr(os.path.basename(p)[:-3], b"".join(D))
        os.replace(tmp, fin)
        fs = sorted(glob.glob(os.path.join(d, "bundle_*.zip")), key=os.path.getmtime)
        for f in fs[:-KEEP]:
            try: os.remove(f)
            except OSError: pass
        for f in glob.glob(os.path.join(d, "bundle_*.zip.tmp")):   # a bundle cut by an exit
            try: os.remove(f)
            except OSError: pass
        self.ctx.inc("bundle_written"); self.log(f"BUNDLE {len(U)} unresolved item(s) -> {fin}")
        return fin
