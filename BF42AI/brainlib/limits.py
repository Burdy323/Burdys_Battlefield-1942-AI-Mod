"""s8t339 THE GAME'S REAL LIMITS (USER 2026-12-04, item 2: learn the game's limits instead of guessed constants).
Guessed / data constants the walkers act on: the kit pick-up key from KITGO_USE_M 1.0 m, a stuck man presses from KITGO_GAME_M 1.1 m (s8t336 /
s8t338 FACTS: the user picked up at 0.46-0.80 m; walkers stood 0.9-1.0 m off); E at a map gun within max(1.6, entryRadius - 0.25) m (s8t332 FACTS:
Type 92 entered by the user from 2.98 / 2.40 m with entryRadius 3.0). Data can be missing or wrong in a mod.
RULES [D] (switch learnlimits), per mod in BF42AI/learned_limits.json:
 KIT   every pick-up press books (distance, took / refused). The press reach = the farthest 0.1 m bin with >= MIN_OK took and a took share >= OK_SHARE
       among presses at or beyond it ... capped [KIT_LO, KIT_HI]; a stuck man presses from that reach (+ EXPLORE_M while fewer than MIN_FAR presses
       beyond it were tried - a refused press costs one of KP_TRIES tries, then the old walk-in). Default (no data): the constant.
 GUN   every gun entry books the distance of the E press that put the man in (per gun template); a final approach that ran out with E pressed books
       its closest press as a refusal. Learned reach per template = the 90th percentile of the entry distances (>= MIN_OK entries), used when it is
       larger than the data reach (never more than GUN_HI); in the last half of a final approach E is also pressed from reach + EXPLORE_M.
 (Seat pitch / yaw limits are not learned: the DLL reports each seat's real limits - B 'glim' - and the gunner aims within them.)"""
import os, json, math

MIN_OK, OK_SHARE, MIN_FAR = 3, 0.5, 4      # [D]
GUN_MIN_OK = 6                             # [D] review s8t339: entries per gun template before its learned reach is used
KIT_LO, KIT_HI, GUN_HI = 0.8, 1.6, 5.0     # [D]
EXPLORE_M = 0.25                           # [D]
KEEP_N = 400                               # [D] samples kept per list


class Limits:
    def __init__(self, ctx, here, mod, log=None):
        self.ctx = ctx; self.log = log or ctx.log; self.mod = (mod or "bf1942").lower(); self.path = os.path.join(here, "learned_limits.json")
        try: d = json.load(open(self.path))
        except (OSError, ValueError): d = {}
        if not isinstance(d, dict): d = {}
        for m in [m for m in d if m != m.lower() and isinstance(d[m], dict)]:   # s8t509: 'BF1942' / 'bf1942', 'EoD' / 'EOD' were kept apart - one mod, one entry
            o, e = d.pop(m), d.setdefault(m.lower(), {}); e["kit"] = ((o.get("kit") or []) + (e.get("kit") or []))[-KEEP_N:]; g = e.setdefault("gun", {})
            for k, v in (o.get("gun") or {}).items(): g[k] = (v + (g.get(k) or []))[-KEEP_N:]
        self.all = d; self.d = d.setdefault(self.mod, {}); self.d.setdefault("kit", []); self.d.setdefault("gun", {})
        self._kr = None; self.dirty = False
        kr = self.kit_reach(None)
        self.log(f"LIMITS start ({self.mod}): {len(self.d['kit'])} kit presses -> pick-up reach {('%.2f m' % kr) if kr else 'not learned yet'}; gun entries for {len(self.d['gun'])} templates")

    # ---------------- kits
    def kit_press(self, dist, ok):
        self.d["kit"].append([round(float(dist), 2), 1 if ok else 0]); self.d["kit"] = self.d["kit"][-KEEP_N:]; self._kr = None; self.dirty = True
        self.ctx.inc("lim_kit_ok" if ok else "lim_kit_no")

    def _kit_bands(self):
        """review s8t339: each 0.1 m band is judged by its OWN presses (the old 'at or beyond' count let the many took-presses at 0.8-0.99 m and the
        exploring refusals at 1.1-1.35 m settle the reach at 1.0 m, under the game's 1.1 m, for good). good = the top of the farthest band with
        >= MIN_OK took and a took share >= OK_SHARE below the first band that is proven bad (>= MIN_OK presses, share under OK_SHARE); bad = that band's
        lower edge (None while no band is proven bad)"""
        if self._kr is not None: return self._kr
        bins = {}
        for s in self.d.get("kit") or []:
            try: b = int(float(s[0]) * 10.0 + 1e-6); q = bins.setdefault(b, [0, 0]); q[0] += 1 if s[1] else 0; q[1] += 1
            except (TypeError, ValueError, IndexError): continue
        good = bad = None
        for b in range(int(KIT_LO * 10 + 1e-6), int(KIT_HI * 10 + 1e-6)):
            t, n = bins.get(b, (0, 0))
            if n >= MIN_OK and t / n < OK_SHARE: bad = b / 10.0; break
            if t >= MIN_OK and t / n >= OK_SHARE: good = (b + 1) / 10.0
        self._kr = (good, bad); return self._kr

    def kit_reach(self, default):
        """the pick-up reach: never under the known value (default) unless a band inside it is proven bad; the learned good band when it is farther"""
        good, bad = self._kit_bands()
        if default is None: return good
        r = default
        if good is not None and good > r: r = good
        if bad is not None and bad < r: r = bad
        return max(KIT_LO, min(KIT_HI, r))

    def kit_press_m(self, default):
        """the distance a stuck man presses the pick-up key from: the reach, + EXPLORE_M while fewer than MIN_FAR presses were tried in the band just
        beyond it (and no band there is proven bad)"""
        r = self.kit_reach(default); good, bad = self._kit_bands()
        if bad is not None and bad <= r + 1e-6: return r
        far = sum(1 for s in (self.d.get("kit") or []) if r <= s[0] < r + EXPLORE_M + 0.05)
        return min(KIT_HI, r + EXPLORE_M) if far < MIN_FAR else r

    # ---------------- guns
    def gun_entry(self, key, dist, ok):
        if not key: return
        L = self.d["gun"].setdefault(key, []); L.append([round(float(dist), 2), 1 if ok else 0]); self.d["gun"][key] = L[-KEEP_N:]; self.dirty = True
        self.__dict__.setdefault("_gr", {}).pop(key, None)
        self.ctx.inc("lim_gun_ok" if ok else "lim_gun_no")

    def gun_reach(self, key):
        """review s8t339: the 90th percentile of the entry distances, from >= GUN_MIN_OK entries, capped at GUN_HI. Entries at or beyond the nearest
        distance where refusals outnumber entries (counting everything at or beyond it) are dropped first - one press that put the man into the NEXT
        gun of a battery would otherwise set the whole template's reach, and refusals could never bring it back.
        Second review: the percentile index is int(0.9 * (n - 1)) (with up to 10 entries the old index was the largest one: one outlier set the
        reach); cached per template until its next sample (asked on every final-approach tick); bisect, not a scan per refusal."""
        gr = self.__dict__.setdefault("_gr", {})
        if key in gr: return gr[key]
        import bisect
        S = [(float(s[0]), bool(s[1])) for s in (self.d["gun"].get(key) or []) if isinstance(s, (list, tuple)) and len(s) >= 2]
        ok = sorted(d for d, k in S if k); no = sorted(d for d, k in S if not k); out = None
        if len(ok) >= GUN_MIN_OK:
            for j, r in enumerate(no):   # the first refusal distance where refusals at or beyond it outnumber the entries at or beyond it caps the reach
                if j and no[j - 1] == r: continue
                if len(no) - j >= len(ok) - bisect.bisect_left(ok, r): ok = ok[:bisect.bisect_left(ok, r)]; break
            if len(ok) >= GUN_MIN_OK: out = min(GUN_HI, ok[int(0.9 * (len(ok) - 1))])
        gr[key] = out
        return out

    # ---------------- file
    def save(self):
        if not self.dirty: return
        try:
            tmp = self.path + ".tmp"; json.dump(self.all, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path); self.dirty = False
        except OSError as e: self.log(f"LIMITS learned_limits.json not written {e!r}")

    def report(self):
        kr = self.kit_reach(None); S = self.d.get("kit") or []
        L = [f"Learned limits (brainlib/limits.py, {self.mod}): kit pick-up reach {('%.2f m' % kr) if kr else 'not learned'} from {len(S)} presses ({sum(1 for s in S if s[1])} took)"]
        for k, v in sorted(self.d["gun"].items(), key=lambda e: -len(e[1]))[:12]:
            r = self.gun_reach(k); L.append(f"  gun {k}: {sum(1 for s in v if s[1])} entries, {sum(1 for s in v if not s[1])} refusals, learned entry reach {('%.2f m' % r) if r else '-'}")
        return L
