"""s8t338 WORLD FREEZE GUARD (USER 2026-12-04 'Tests done' after v59z237; the mod must audit itself on any map - a pause or a quit must not teach it
anything).
FACTS [V logs 2026-12-04 bf42brain_20261204_182333_prev / the 18:37-18:47 bf42brain.log + autobrain.log]: both sessions the player ended by quitting
froze the game for ~30 s before it closed - the shot counter ('ROUNDS all') stood still from 18:23:00 / 18:47:27 while state packets kept coming
(later 'recv error ConnectionResetError' until 'GAME GONE'). Every walker then counted as stuck: stuck= 872 -> 1081 (+209) and 166 -> 511 (+345; the
whole 10 min before: 166); the stuck ledger booked 766 bot-s in that round (3.9 %; normal rounds 0.7-1.1 %) on spots nobody had trouble with;
WATCHDOG disabled 19 building links (18:23:21 'still 20 s'); swim exits were marked bad (18:47:30-34 'exit stalled'). The normal round ends were
clean (stuck= flat in the 8 s after the last shot). The DLL's 'S <tick>' is its own send counter (bf42ai.c: tick++ per state sent), no game clock.
The player was alive and firing 22 s before the 18:47:27 freeze (HUMANHIT / 'human fires toward us' 18:47:05).
RULE [D]: the world is FROZEN when no soldier / vehicle of the state packet AND the player changed for FREEZE_S - position / height (FREEZE_EPS_M),
heading / gun yaw / gun pitch (FREEZE_EPS_DEG), pose, seat, dying, rounds in the weapon / the seat's gun, the player's view direction - with
FREEZE_MIN or more entries and the player in the state (review: soldiers that idle or push into a wall can repeat their numbers exactly; without
the player, or with the player dead, only a state-packet gap of FREEZE_S counts); a soldier that appears / goes (spawn, death, seat) means the world
runs. A freeze without a packet gap lifts after FREEZE_MAX_S and comes back only after the world moved (review: a false 'frozen' - everybody idle or
wedged, the player away from the keys - must not hold the stall detectors for long; the quit froze ~30 s).
While it is frozen the stall detectors take the time / place as their new start instead of counting it: the Mover's stuck windows and jump results
(move.py), the stuck ledger (stuckaudit.py), the WATCHDOG, through-building link fails, the swim-exit stall (bf42brain), the building walker's
segment / stall timers (nav3d.py), the vehicle stuck check (crew.py), the gun walk's 3D stall (gunuse.py), the bank learning (pocket.py). Commands
still go out - the bots walk on; the freeze ends when anything moves. FREEZE start / end / lifted log lines; counters freeze_n, freeze_s, freeze_cap.
Switch freezeguard (0 = off)."""
FREEZE_S = 1.0          # [D] the Mover's stuck window is 1.5 s: a freeze is known before the first false stuck of a walking man
FREEZE_MIN = 6          # [D] fewer entries (round start, spawn screen) never count as a frozen world
FREEZE_EPS_M = 0.005    # [D] a paused game repeats the positions exactly; any real move is far larger over 1 s (also the view vector's x / z)
FREEZE_EPS_DEG = 0.05   # [D]
FREEZE_MAX_S = 90.0     # [D] review: the longest 'frozen' without a packet gap (the quit: ~30 s)


class Freeze:
    def __init__(self, ctx, log=None):
        self.ctx = ctx; self.log = log or (ctx.log if ctx is not None else print)
        self.ref = None; self.t_move = None; self.frozen = False; self.t0 = None; self.n = 0; self.secs = 0.0; self.lifted = False

    @staticmethod
    def _snap(bots, human, hfwd=None):
        """{id: (metres, degrees, exact)} for every entry with a position; 'H' = the player (position + view x / z)"""
        out = {}
        for j, b in (bots or {}).items():
            x = b.get("x")
            if x is None: continue
            out[j] = ((x, b.get("y") or 0.0, b.get("z") or 0.0), (b.get("hd") or 0.0, b.get("gyaw") or 0.0, b.get("gpitch") or 0.0),
                      (b.get("pose"), b.get("seated"), b.get("dying"), b.get("ammo"), b.get("gammo")))
        if human is not None:
            out["H"] = (tuple(float(v) for v in human) + (tuple(float(v) for v in hfwd[:2]) if hfwd else ()), (), ())
        return out

    @staticmethod
    def _changed(a, r):
        (m, g, k), (m0, g0, k0) = a, r
        if k != k0 or len(m) != len(m0) or len(g) != len(g0): return True
        if any(abs(p - q) > FREEZE_EPS_M for p, q in zip(m, m0)): return True
        return any(abs((p - q + 180.0) % 360.0 - 180.0) > FREEZE_EPS_DEG for p, q in zip(g, g0))

    def update(self, now, bots, t_state=None, human=None, hfwd=None):
        """once per main loop after the pump -> True while the world stands still"""
        snap = self._snap(bots, human, hfwd); ref = self.ref
        moved = ref is None or snap.keys() != ref.keys() or any(self._changed(v, ref[j]) for j, v in snap.items())
        stale = t_state is not None and now - t_state > FREEZE_S
        if moved and not stale:
            self.ref = snap; self.t_move = now; self.lifted = False
            if self.frozen: self._end(now)
            return False
        if self.t_move is None: self.t_move = now
        if self.frozen and not stale and now - self.t0 > FREEZE_MAX_S:
            self._end(now, cap=True); self.lifted = True
        if not self.frozen and now - self.t_move >= FREEZE_S and (stale or (not self.lifted and len(snap) >= FREEZE_MIN and "H" in snap)):
            self.frozen = True; self.t0 = self.t_move if not self.lifted else now; self.n += 1
            if self.ctx is not None: self.ctx.inc("freeze_n")
            self.log(f"FREEZE start: nothing moved for {now - self.t_move:.1f} s ({len(snap)} in the state{', no state packet' if stale else ', the player too'}) "
                     f"- the stall detectors (stucks, ledger, watchdog, link fails, swim stalls) pause")
        return self.frozen

    def _end(self, now, cap=False):
        d = now - (self.t0 if self.t0 is not None else now); self.secs += d; self.frozen = False
        if self.ctx is not None:
            self.ctx.inc("freeze_s", int(round(d)))
            if cap: self.ctx.inc("freeze_cap")
        if cap: self.log(f"FREEZE lifted after {d:.0f} s (longer than {FREEZE_MAX_S:.0f} s with state packets coming: no pause / quit seen that long) - the stall detectors run again until the world moves")
        else: self.log(f"FREEZE end after {d:.1f} s - the stall detectors run again")
