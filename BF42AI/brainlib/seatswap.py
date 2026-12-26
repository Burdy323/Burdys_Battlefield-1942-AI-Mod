"""v59z49 SEAT SWAP (USER s8t93: 'make it so if you're in a landing craft and press 1, the bot automatically switches seats if there is an
available seat to switch to'). Switch seatswap.
FACTS used: DLL v103zy 'hkeys' -> 'hkeys <presses of 1> <presses of F1> seat <human seat PCO> root <its vehicle root>' (presses counted by the
DLL key thread since the last call; the human drives when seat == root - a driver's seat IS the root [V v53b]); 'use <i>' on a seated bot =
the game's own Use = exit [V DLL v97 'exited']; 'use <i> <root> gunner' = enter a free non-driver seat of that vehicle within 5 m [V v102y]
(landing-craft passenger seats are entered as 'gunner' seats [V s8t91 'wanted passenger, game gave gunner']); Lcvp driver exit location
0/1.95/3.5 = inside the boat [V Objects.rfa lcvp/objects.con]; 'hkeytap <vk> <scan>' = one key tap on the human's keyboard (keybd_event)
[U: whether the game reads an injected F1 as its seat-1 switch - if not, the human presses F1 himself].
DESIGN [D]: the human sits in a landing craft that a brain bot drives and presses 1 (or F1) -> if the craft has a free seat, the bot leaves the
driver seat (E), the DLL taps F1 for the human (game seat 1 = driver), the bot takes a free passenger seat ('use ... gunner'). No free seat ->
the bot says so in chat. The human already driving, or no bot in the driver seat -> 1 just taps F1. While the human drives, brain men in
that boat get out the same way as from any boat the brain does not drive (stopped in shallow water - naval.craft_tick), gunner seats too."""
import math, time
from . import switches as _sw
# s8t454 SEATKEY (USER 2026-12-17 FH Tarawa: 'the driver got out, got back in, drove towards a distant friendly destroyer ... got out, got back in').
# FACTS [V bf42brain.log 00:14:22 + 00:15:14, the player's Controls *.con]: F1 / F2 / F3 are c_PIRadio1-3 in all 12 key sets, the number keys 1-6 are
# c_PIMenuSelect1-6 (seats in a vehicle); 'RADIO HUMAN says ROGER' stands in the same second as 'SEATSWAP key F1 ... leaves the driver seat for the
# player', both times 'player drives: False' - the player's radio key threw the driver out of a moving LCT, and the F1 tap meant as 'seat 1' pressed
# the radio a second time. RULE: only '1' asks for the wheel, and '1' is what gets tapped. Switch seatkey (0 = F1 counts and is tapped, as before)
SEATKEY_ON = _sw.flag("seatkey", True)
POLL_S, INFO_S = 0.25, 3.0          # hkeys poll period; the human seat info counts this long
EXIT_EVERY_S, EXIT_TRIES = 1.2, 4   # 'use' (exit) resend gap (game Use cooldown 1 s [V DLL]) and tries
ENTER_AFTER_S, ENTER_EVERY_S = 1.0, 1.2   # the bot re-enters this long after its exit (the human's seat switch first), then every ...
JOB_MAX_S = 12.0                    # a swap gives up after this long
VK_F1, SCAN_F1 = (0x31, 0x02) if SEATKEY_ON else (0x70, 0x3B)   # the key tapped for the player: '1' (seat 1) / before s8t454 F1 (virtual key, set-1 scan code)
TAP_NAME = "1" if SEATKEY_ON else "F1"


def _hx(s):
    try: return int(str(s), 16)
    except (TypeError, ValueError): return None


class SeatSwap:
    def __init__(self, ctx, naval, crew):
        self.ctx, self.nv, self.crew = ctx, naval, crew
        self.n1 = self.nF = 0; self.hseat = self.hroot = None; self.t_info = -1e9; self.t_poll = 0.0
        self.jobs = {}; self.t_msg = -1e9
        ctx.on("hkeys", self._on)

    def _on(self, data):
        p = data.split()
        try:
            self.n1 += int(p[1]); self.nF += int(p[2])
            if len(p) >= 7: self.hseat, self.hroot = _hx(p[4]) or None, _hx(p[6]) or None; self.t_info = time.time()
        except (IndexError, ValueError): return

    # ---------- helpers ----------
    def human_craft(self):
        from .naval import CRAFT_VT
        for v in self.crew.veh.v.values():
            if "H" in (v.get("crew") or []) and CRAFT_VT.get(v.get("vtype")) == "lcvp" and self.crew.veh.alive(v): return v
        return None

    def human_drives(self, W, now):
        """the human sits in W's driver seat (DLL seat == root, fresh info)"""
        r = _hx(W.get("root")) if W else None
        return bool(r and self.hroot == r and self.hseat == r and now - self.t_info < INFO_S)

    def _say(self, i, msg, now):
        if now - self.t_msg < 3.0: return
        self.t_msg = now; self.ctx.send(f"chat {i} {msg}")

    # ---------- per tick ----------
    def tick(self, now):
        if now - self.t_poll >= POLL_S: self.t_poll = now; self.ctx.send("hkeys")
        if SEATKEY_ON and self.nF: self.nF = 0; self.ctx.inc("seatswap_radio_key")   # s8t454 SEATKEY: F1 is the radio
        if not (self.n1 or self.nF): return
        k1, kF = self.n1, self.nF; self.n1 = self.nF = 0
        W = self.human_craft()
        if W is None: self.ctx.inc("seatswap_key_noboat"); return   # '1' anywhere else (weapon select, chat ...) - nothing to do
        key = "1" if k1 else "F1"
        self.ctx.inc("seatswap_key_" + key)
        if self.human_drives(W, now): self.ctx.inc("seatswap_already"); return
        drv = self.crew.driver_of(W)
        if drv is None:   # driver seat free: the game's own F1 moves the human (tap it for a '1')
            if key == "1": self.ctx.send(f"hkeytap {VK_F1} {SCAN_F1}"); self.ctx.inc("seatswap_tap_free")
            self.ctx.log(f"SEATSWAP key {key} in {W['name']}: driver seat free" + (f" - {TAP_NAME} tapped for the player" if key == "1" else " - the game moves the player"))
            return
        if not isinstance(drv, int) or drv in self.jobs: return
        crew_ = W.get("crew") or []
        rel = [j for j, r_ in self.nv.released.items() if r_[0] == W["root"] and j not in crew_ and now - r_[2] < 120.0]
        free = len(self.crew.seats(W)) - len(crew_) - len(W.get("pcrew") or []) - len(rel)
        if free <= 0:
            self.ctx.inc("seatswap_nofree"); self._say(drv, "No free seat to switch to", now)
            self.ctx.log(f"SEATSWAP key {key} in {W['name']}: bot{drv} drives, no free seat (crew {crew_}, seats {len(self.crew.seats(W))})"); return
        self.jobs[drv] = dict(root=W["root"], name=W.get("name"), phase="exit", t0=now, tries=0, t_last=-1e9, t_exit=None, n_enter=0)
        self.ctx.inc("seatswap_start")
        self.ctx.log(f"SEATSWAP key {key} in {W['name']}: bot{drv} leaves the driver seat for the player ({free} free seat{'s' if free > 1 else ''}, crew {crew_})")

    def step(self, i, b, now):
        """-> True while bot i is in a seat swap (this module drives it)"""
        J = self.jobs.get(i)
        if J is None: return False
        W = self.crew.veh.v.get(J["root"])
        if W is None or now - J["t0"] > JOB_MAX_S:
            self.jobs.pop(i, None); self.ctx.inc("seatswap_timeout")
            self.ctx.log(f"SEATSWAP bot{i} gave up in phase {J['phase']} after {now - J['t0']:.1f} s" + (" (boat gone)" if W is None else "")); return False
        if J["phase"] == "exit":
            if b.get("veh") == J["root"]:   # still in the driver seat
                if now - J["t_last"] >= EXIT_EVERY_S and J["tries"] < EXIT_TRIES: J["t_last"] = now; J["tries"] += 1; self.ctx.send(f"use {i}"); self.ctx.inc("seatswap_exit_use")
                self.nv.hold_ctl(i, now); return True
            # out of the driver seat: the brain forgets it as this boat's driver / trip driver, the player gets F1
            self.nv.craft_board.pop(i, None); self.nv.released.pop(i, None); self.ctx.plan.pop(i, None)
            fe = getattr(self.nv, "ferry", None)
            if fe is not None:
                fe.st.pop(J["root"], None); fe.unload.pop(J["root"], None); fe.exiting.pop(i, None)
            self.ctx.send(f"hkeytap {VK_F1} {SCAN_F1}"); self.ctx.inc("seatswap_tap")
            J["phase"] = "enter"; J["t_exit"] = now; J["t_last"] = -1e9
            self.ctx.log(f"SEATSWAP bot{i} out of the {J['name']} driver seat after {now - J['t0']:.1f} s at ({b['x']:.1f},{b.get('y', 0):.1f},{b['z']:.1f}) - {TAP_NAME} tapped for the player")
        # phase enter: back into a free passenger seat of the same boat
        Wb = self.crew.vehicle_of_bot(i)
        if Wb is not None and Wb.get("root") == J["root"] and b.get("veh") != J["root"]:
            self.nv.craft_board[i] = (J["root"], "passenger"); self.jobs.pop(i, None); self.ctx.inc("seatswap_done")
            self.ctx.log(f"SEATSWAP bot{i} took a passenger seat of the {J['name']} {now - J['t0']:.1f} s after the key (player drives: {self.human_drives(W, now)})"); return False
        if b.get("veh") == J["root"]:   # back in the driver seat (the player did not switch in time) -> out again
            J["phase"] = "exit"; J["tries"] = 0; J["t_last"] = -1e9; self.nv.hold_ctl(i, now); return True
        if now - J["t_exit"] >= ENTER_AFTER_S and now - J["t_last"] >= ENTER_EVERY_S:
            J["t_last"] = now; J["n_enter"] += 1; self.ctx.send(f"use {i} {J['root']} gunner"); self.ctx.inc("seatswap_enter_use")
        self.ctx.send(f"ctl {i} 0 0 300"); return True
