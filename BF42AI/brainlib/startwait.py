"""s8t456 STARTWAIT (USER 2026-12-17, an FHSW player on release 0.1: 'bots stay idle while I am near them and only run as they did before if I fly far away'; 'Fix all three').
FACTS [V bf42ai.c owned() / setInput hook / onPlan]: the DLL zeroes every AI bot's inputs from the start of the round until the brain drives or says 'native 1'; a brain that sends
nothing for 5 s no longer stops the game AI's plans. [V BF1942.exe 0x71DBF0 AILODManager + AIdefault.con 'aiSettings.createLODManager 200 2']: the game picks a detail level per bot by
its distance to the human players; from about 200 m on its move action is EntryMoveToMediumSoldier (0x783C50), which writes the soldier's position itself and needs no inputs. So while
the brain was busy at its start (the first read of every level of a mod, tools/modgen.py: up to 300 s) the bots near the player stood and the far ones ran.
RULES [D]: 'native 1' (the game's own AI plays) goes out
  - at once when the start is known to take long: many levels to read for the first time, mod data that is being made (slow());
  - LATE_S after the brain's start in any case, from a thread of its own, so a step that blocks the brain cannot hold it up.
A normal start (9-49 s on the user's PC [V logs 12-13 .. 12-17]) never reaches this: the bots wait for the brain as before (USER 2026-11-05 'no more Game AI handoffs').
On a map with ships the early hand-over waits for LATE_S too: the game's move action puts men through ship decks (v103w) and the DLL keeps its plans off for just that minute.
Never on objective maps (USER 2026-12-08, allowed()). The brain's first driving command ends native mode in the DLL. Switch startnative (0 = as before)."""
import os, json, time, threading
LATE_S = 60.0    # [D] = the DLL's own start-up plan skip (bf42ai.c onPlan pre_)
CHAT = "AI brain still loading - the game's own AI plays until it is ready"

def ships(here, key):
    """True when the map's own data knows a ship on it"""
    try: return bool(json.load(open(os.path.join(here, "Maps", key, "naval.json"))).get("ships_on_map"))
    except (OSError, ValueError, AttributeError, TypeError): return False

class StartWait:
    def __init__(self, ctx, here, t_start, allowed, key, addr, log=print, late=LATE_S):
        self.ctx, self.here, self.t0, self.allowed, self.key, self.addr, self.log, self.late = ctx, here, t_start, allowed, key, addr, log, late
        self.sent = False; self.over = threading.Event(); self.lock = threading.Lock()
        self.th = threading.Thread(target=self._run, name="startwait", daemon=True); self.th.start()

    def _tx(self, s): self.ctx.sock.sendto(s.encode(), self.addr)   # not ctx.send: its counters and batches belong to the brain's own thread

    def _native(self, why):
        with self.lock:
            if self.sent or self.over.is_set() or not self.allowed(): return False
            try: self._tx("native 1"); self._tx("chat -1 " + CHAT)
            except OSError as e: self.log(f"STARTWAIT native 1 not sent: {e!r}"); return False
            self.sent = True
        self.log(f"STARTWAIT native 1 after {time.time() - self.t0:.0f} s: {why} - the game's own AI plays until the brain drives"); return True

    def _run(self):
        while not self.over.wait(0.5):
            if self.sent or time.time() - self.t0 < self.late: continue
            try: self._native(f"the start takes longer than {self.late:.0f} s")
            except Exception as e: self.log(f"STARTWAIT failed {e!r}"); return

    def slow(self, why):
        """the brain knows that the next step takes long"""
        k = self.key()
        if k and ships(self.here, k) and time.time() - self.t0 < self.late:
            self.log(f"STARTWAIT {why}: a map with ships - the bots wait until {self.late:.0f} s after the start"); return False
        return self._native(why)

    def recheck(self):
        """the level is known now: an objective map takes its bots back (they wait for the brain)"""
        with self.lock:
            if not self.sent or self.over.is_set() or self.allowed(): return
            try: self._tx("native 0")
            except OSError: return
            self.sent = False
        self.log("STARTWAIT native 0: an objective map - the bots wait for the brain")

    def done(self):
        """the brain drives from here on (or leaves the round: then it has sent its own 'native')"""
        with self.lock: self.over.set()
