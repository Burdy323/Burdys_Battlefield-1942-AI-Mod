"""v59z180 ONE-MAN CREW SEAT SWITCH (USER 2026-11-24: 'when Flanktanks lose their gunner, they drive around without firing ... Multi crew vehicles
with multiple positions (artillery, Flanktanks, etc), and no second crew member, should have the AI switching between positions to both drive and
shoot (i.e. an artillery vehicle without a gunner should have the driver switching to the gun to shoot when necessary)').
FACTS used: vehicles_<mod>.json seats - FlakPanzer driver FlakPanzer_MG42 / gunner FlakPanzerGunBarrel (300 m/s), R75 driver R75Horn / gunner MG42,
HD_XA42 HarleyHorn / HDBrowning, Priest / Wespe driver no weapon / gunner artillery; Sherman / PanzerIV keep the main gun in the driver seat.
The DLL has no seat change for a bot: 'use <i>' on a seated bot = the game's Use = exit (1 s cool-down) [V DLL v97], 'use <i> <root> driver|gunner'
= enter that seat of the vehicle within reach [V DLL v102y, crew.py BOARD / seatswap.py]; a driver's seat IS the vehicle root [V v53b].
RULE [D]: a bot alone in a vehicle (no other bot, no player) whose gun on another seat beats the driver seat's (gun_better):
- driver -> gunner: artillery standing at its battery; any other role when the team saw an enemy within SOLO_ENGAGE_M (the gun's reach, capped)
  in the last SOLO_SEEN_S - the vehicle halts, the bot gets out (E every 1.1 s) and enters the gun seat ('use i root gunner' every 1.2 s);
- gunner -> driver: nothing SEEN in the gun's arc for SOLO_IDLE_S (MG / flak: gunner.st seen_t), for artillery no shot for SOLO_ARTY_IDLE_S or a
  known enemy within SOLO_ARTY_FLEE_M; not before SOLO_MIN_SEAT_S in the seat;
- a job gives up after SOLO_JOB_S; the same bot does not start another swap for SOLO_COOL_S. SOLOSWAP lines, soloswap_* counters.
v59z181 SEAT KEY FIRST (USER 2026-11-24: 'can you make it so bots switch seats without having to dismount their vehicle to do it?'): DLL v105g lets
'ctlx i <34+k> 1' set the bot's c_PIRadio<k+1> slot (= the player's F<k+1>, his seat change in a vehicle) with its mask bit; a swap now presses
F<seat> (KEY_HOLD_S down every KEY_EVERY_S) while still seated - the driver still brakes first - and gets out + in only when the seat has not
changed after SOLO_KEY_S; a vehicle type whose key never worked in KEY_FAIL_MAX tries is swapped by exit + enter for the rest of the round [D]
[U the game taking F-key seat changes from an AI player's input - first game test].
v59z182 NUMBER KEYS (USER 2026-11-24: 'its the number keys, 1-8, not the F keys that change seats'): F1-F8 are radio commands. FACTS [V static
BF1942.exe]: a seated player's MenuSelect1-9 (keys 1-9, slots 14-22) are handled by GameLogic 0x4AAEE0 (position index = key - 1; free seat -> exit +
enter in the same frame), for AI players too. DLL v105h 'seat <i> <key>' runs that code directly; key 0 lists the positions ('<key>:free|occ:<seat
template>'). The key phase now lists first, picks the key whose seat template is the data's seat 'pco' (else data index + 1) and sends 'seat i key';
the reply says switched / occupied / nopos / notallowed / exit refused / enter refused. Fallbacks unchanged (exit + enter; KEY_FAIL_MAX per type)."""
import math, re, time
from .core import occupied   # s8t347 (DLL v105s pcrew)

# s8t335 (FACT [V r335 analysis C]: a lone OpelblitzAmmo driver tried the supply seat 5/10/5/0/1/5 times a round - 'no seat change in place' then 'gave up
# (timeout) in phase enter after 10.0 s', 10 s neither driving nor shooting each time): a vehicle type whose walk-in to the gun seat timed out
# ENTER_FAIL_MAX times is not swapped again this session (soloswap_type_off) [D]
ENTER_FAIL_MAX = 2
SOLO_KEY_S, KEY_FAIL_MAX, KEY_LIST_EVERY_S = 1.6, 2, 0.5   # v59z182: 'seat' list / switch replies within SOLO_KEY_S, else exit + enter
SOLO_ENGAGE_M, SOLO_SEEN_S, SOLO_IDLE_S, SOLO_ARTY_IDLE_S, SOLO_ARTY_FLEE_M = 250.0, 3.0, 6.0, 30.0, 120.0
SOLO_MIN_SEAT_S, SOLO_JOB_S, SOLO_COOL_S = 5.0, 10.0, 12.0
SOLO_STOP_V, SOLO_STOP_S = 1.0, 4.0   # the driver brakes below this speed (at most this long) before it gets out (stop_tick)
EXIT_EVERY_S, ENTER_AFTER_S, ENTER_EVERY_S = 1.1, 0.8, 1.2
SOLO_ROLES = ("tank", "td", "apc", "jeep", "arty")
_MG_HINTS = ("mg", "browning", "horn", "bren", "dp28", "maxim", "breda", "lewis")
# s8t333 VEHICLE MORTAR SEAT (USER 2026-12-03 FH Foy: 'The M4A1 has a mortar around the back of it that Allied bots should use. It's the 3 position on the
# vehicle. I did not notice any allied bots use the mortar'). FACTS [V vehicles_FH.json m4a1 seat 2 = key 3 M4A1MortarPCO: M4A1MortarFirearm 100 m/s,
# gravity x2, splash 15 m, pitch -86..-36 (36-86 deg up), yaw -25..+25; FH objects.con: the mount is set at rotation -180 (it fires over the rear);
# bf42brain.log 03:2x: the seat was reached only by SoloSwap (a lone driver: gun_seat picks the cannon class), 'tgt -' every tick - the enemies were ahead,
# outside the rear +-25 deg arc; 1 shell (bot39 03:26:31); VGUNLEAVE after VG_IDLE_S 8 s took the man out before check_back (SOLO_COOL_S 12 s) could
# bring him back to the wheel; he re-boarded as driver and swapped again]. NOW [D] (switch vmortar):
#  - a seat whose lowest elevation is >= IND_SEAT_EL is a mortar seat (ind_seat); a lone driver swaps to it only with a known enemy inside its window
#    IND_SEAT_MIN_M .. reach (v^2 / g x gravity_mod x IND_REACH_F) and the vehicle below 1 m/s;
#  - its mount heading over the hull is learned by the gunner module (gunner.ind_mount, per vehicle type; seed MORT_SEED from objects.con); when the
#    enemy lies outside the arc the driver first turns the hull (want_gun -> 'face', crew.drive faces the bearing), then swaps;
#  - a man in a passenger seat of a standing APC moves to a free mortar seat by number key (pax_to_mortar) with an enemy in its window;
#  - the gunner module asks the driver to turn the hull for a target outside the arc (gun_want_hd, as for limited-traverse guns) and an APC halts while
#    its mortar works (crew.mort_want, at most MORT_HOLD_S in MORT_HOLD_S + MORT_OFF_S);
#  - a lone gunner in a driverless vehicle is not put out by VGUNLEAVE (bf42brain): check_back takes him to the wheel.
from . import switches as _sw
MORT_ON = _sw.flag("vmortar", True)
# s8t368 SOLOSEAT (USER 2026-12-08 Wake quick test: a lone M3A1 driver under fire never fired its Browning). FACTS [V bf42brain.log 01:36:06-01:36:50 bot62,
# DLL BF42AI.log RELINKSEAT / RELINK bot 62 x5 each; vehicles_bf1942.json m3a1: seat 0 driver no weapon, seat 1 = key 2 M3A1Browning_PCO1, yaw 0/0, pitch -6/45]:
# 'number key 2' -> DLL 'switched' -> 'CREW bot62 left the driver seat' + VANISH the same second (the DLL relinks his soldier at the seat), 'SPAWNSEL bot62
# t2 dead' 2 s later, VEHS 'crew -' while he sat in the gun; _key_step counted a swap only from the V-row crew list, so 4 s in it said 'no seat change in
# place' (SOLO_KEY_S ran on through the row gap), pulled him out, the walk-in waited on the same missing crew entry until SOLO_JOB_S ('gave up (timeout) in
# phase enter'); 'GUNNER bot62 mounted ... limits (0.0, 0.0, -6.0, 45.0)' came right after, and check_back sent him to the wheel in the same second
# ('nothing seen for 6 s', seat_t never set on a timeout, a KNOWN enemy at 99 m did not count); GUNUSE took him mid-swap as a free man. RULE [D] (switch
# soloseat): a 'switched' DLL reply + the man seated in a non-driver seat of that vehicle (gun limits = the target seat's) is done with the crew list lagging;
# the SOLO_KEY_S clock stops while his row is missing (at most SOLO_KEY_ROW_S); in phase enter (and at the job timeout) seated in the target seat by its gun
# limits is done; every job end sets the seat clock (seat_t), a job start clears it; check_back keeps him on the gun while a known enemy is within the gun's
# reach (SOLO_SEEN_S), the gunner has a target or the hull lost hp within SOLO_HIT_S; a man in a swap job (busy) is no free man for gunuse and not dead
# for spawnsel. Review: no stay while a tank / AT gun threatens the half-track (crew.apc_threat - it must flee: soloswap_stay_apcthreat); a job whose row
# was missing over SOLO_DEAD_GAP_S (died) is dropped with no failure counted (soloswap_rowgap_drop). 0 = as before.
SOLOSEAT_ON = _sw.flag("soloseat", True)
SOLO_KEY_ROW_S, SOLO_ROW_GAP_S, SOLO_HIT_S, SOLO_BUSY_MAX_S, SOLO_LIM_TOL, SOLO_NEAR_M = 5.0, 0.6, 4.0, 25.0, 0.6, 10.0   # SOLO_HIT_S = crew.APC_HIT_S
SOLO_DEAD_GAP_S = SOLO_KEY_ROW_S + 2.0   # s8t368 review: a swap job's row missing longer than this = he died (spawnsel ABSENT_S 2 s on top of the relink gap)
# s8t368 SOLOTYPEOFF (same test). FACTS [V counters 01:37:29]: soloswap_type_off=285, soloswap_fail=2, soloswap_key_fail=2 - the two row-gap timeouts above
# switched the swap off for every M3A1 for the whole session (ENTER_FAIL_MAX per vehicle type) and the number key for the type (KEY_FAIL_MAX) although
# the DLL replied 'switched' both times. RULE [D] (switch solotypeoff): walk-in failures count per vehicle (root) and expire after ENTER_FAIL_EXPIRE_S;
# only a timeout with the man on foot or in another vehicle counts (never a row / crew-list gap or a late seat); no number-key failure is counted when
# the DLL replied 'switched'. 0 = as before.
SOLOTYPEOFF_ON = _sw.flag("solotypeoff", True)
ENTER_FAIL_EXPIRE_S = 180.0
# s8t369 CREWGAP (USER 2026-12-08 Wake test 13:34). FACTS [V bf42brain.log 13:39:34]: the M3A1 gunner bot21's B row vanished while he sat (VANISH bot21,
# no death; DLL RELINKSEAT) - the V-row crew dropped him too (DLL botBody 0 -> no seat), 'SOLOSWAP bot14 alone in M3A1: to the gunner seat' pressed key 2
# into the taken seat. RULE [D] (switch crewgap, rule at crew.CREWGAP_ON): alone() is False while another man's last row (at most crew.CREWGAP_S ago, row
# missing now) sat in this vehicle (crew.gap_mates). 0 = as before.
# s8t369 SOLOAPC (same test). FACTS [V log 13:48:02-13:49:27 bot45 Ho-Ha 8 swaps, bot25 / bot5 13:50-13:51; counter soloswap_stay_apcthreat 257]:
# _stay_why sends the lone gunner back to the wheel while crew.apc_threat holds, want_gun had no such check and took him to the gun again after
# SOLO_COOL_S 12 s. RULE [D] (switch soloapc): want_gun is False for a half-track while crew.apc_threat holds (as _stay_why). 0 = as before.
SOLOAPC_ON = _sw.flag("soloapc", True)
# s8t422 SOLOLANE (USER 2026-12-11: 'I notice vehicles getting stuck in traffic jams/clipping on each other'. FACTS [V bf42brain.log 14:56
# round]: 29 VJAM in the 9 m one-lane water crossing at (655-663, 1240-1336): the lone Type63 driver bot38 leading it swapped to the gun
# ('SOLOSWAP ... enemy 248 m', 1 m map open 8.5 m across its hull) and stood there 70+ s while Gaz69 bot29 / Gaz69c bot46 behind it jammed
# again and again): a lone driver in a narrow lane (crew.in_lane) with an own crewed vehicle within SOLOLANE_NEAR_M does not swap to the gun
# (nor stop for the mortar); a lone gunner there swaps back to the wheel before SOLOSEAT's reasons to stay [D]
SOLOLANE_ON = _sw.flag("sololane", True)
# s8t423 PAXGUN / PAXWHEEL (USER 2026-12-11 test: 'Passenger bots should always default to the positions on the vehicle that has weapons' +
# 'bots sitting idle in jeeps in the passenger seat ... they should get in the driver seat or get out'): a man seated in a land vehicle's seat
# without a gun moves to its free gun seat by number key (pax_to_gun, once per boarding); in a driverless stopped vehicle the lowest-numbered
# man aboard takes the wheel (check_back)
PAXGUN_ON = _sw.flag("paxgun", True)
PAXWHEEL_ON = _sw.flag("paxwheel", True)
PAXGUN_ROLES = ("jeep", "apc", "tank", "td", "arty")
PAXWHEEL_IDLE_S = 3.0   # [D]
# s8t447 WETWHEEL (USER 2026-12-15 FH Tarawa: "Bots that spawned in the LVT4's sat still majority of the time as opposed to spawning and instantly
# moving towards the shore"). FACTS [V replay 20261215-025521 + bf42brain 02:55 round]: 11 stretches of 21-51 s (322 s) with men aboard a still
# LVT4, 10 at its spawner; LVT 1638: two men spawned into it at 03:00:22, its driver bot24 (killed 03:00:08) came back as its driver at 03:00:31,
# then "load" held it 12 s more; PAXWHEEL and the lone back-swap both skipped a vehicle afloat (veh_wet - meant for a DRIVER leaving the
# wheel). RULE [D] (switch wetwheel): a driverless vehicle afloat - the lowest-numbered bot aboard takes the wheel after WET_WHEEL_S, enemies
# seen or not (WET_WHEEL_H_S when the human is aboard: he may be at the wheel)
WETWHEEL_ON = _sw.flag("wetwheel", True)
WET_WHEEL_S, WET_WHEEL_H_S = 1.5, 6.0
SOLOLANE_NEAR_M = 20.0
# s8t435 WHEELCALL (facts and rule at crew.WHEELCALL_ON): a man aboard takes the wheel of a vehicle that holds one of ours up
WHEELCALL_ON = _sw.flag("wheelcall", True)
# s8t436 SOLOGUNSEE (USER 2026-12-13, Op Hastings: 'I saw the occasional AI sitting around in the gunner seat of jeeps with no driver, away from
# combat'). FACTS [V bf42brain.log + replay of that round]: bot56 sat 62 s on a Gaz69's gun at his own base: 'SOLOSWAP ... enemy 49 m', 0 shots, his
# gunner saw nothing; want_gun and _stay_why counted every entry of crew.known_enemies within 250 m - parked empty vehicles, planes, helicopters and
# men behind hills included - and 'known enemy' held him there as long as the entry was renewed. RULE [D] (switch sologunsee): empty vehicles never
# count, aircraft and their crews only for a flak vehicle; a known enemy holds a gunner who has seen no target for at most SOLO_BLIND_S; a stint
# without a seen target blocks the swap in this vehicle for SOLO_BLIND_BLOCK_S (an enemy within SOLO_CLOSE_M or a hull hit lifts it). 0 = as before.
SOLOGUNSEE_ON = _sw.flag("sologunsee", True)
SOLO_BLIND_S, SOLO_BLIND_BLOCK_S, SOLO_CLOSE_M = 10.0, 45.0, 40.0
WHEELKEEP_S, WAY_LOOK_M, WAY_NEAR_M, WAY_LANE_M, WAY_WIDE_M = 15.0, 40.0, 3.0, 25.0, 12.0   # [D]
IND_SEAT_EL, IND_SEAT_MIN_M, IND_REACH_F, IND_REACH_MAX = 20.0, 40.0, 0.9, 700.0
MORT_SEED = {"m4a1": (180.0, 0.0, 25.0)}   # vehicle name -> (mount heading - hull heading, arc centre, arc half width) until the gunner measured it
# review s8t333: the window's near edge is the range at the seat's top elevation (the gunner aims at most el_max - 0.5: M4A1 86 deg -> ~80 m); targets as
# the gunner takes them (gunner.IND_MEM_S 8 s, no planes / plane crews, crewed vehicles only); a hull turn ('face') gives up after FACE_GIVEUP_S [D]
IND_MEM_S, FACE_GIVEUP_S = 8.0, 12.0
# s8t334 LONE-DRIVER MORTAR FACE (FACTS [V r334 analysis C]: 53 hull turns, 40 give-ups (median 35 deg short - crew's face budget FACE_MAX_S 6 s of the
# 12 s wait), 8 swaps, 2 shells; a give-up blocked only SOLO_COOL_S 12 s): the enemy must sit MORT_ALIGN_PAD inside the arc; a give-up blocks the
# next try SOLO_COOL_S + FACE_GIVEUP_BLOCK_S; crew turns a mortar face for crew.MORT_FACE_MAX_S (= FACE_GIVEUP_S) to MORT_FACE_TOL_DEG. [D]
MORT_ALIGN_PAD, FACE_GIVEUP_BLOCK_S = 15.0, 48.0
_PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")


def _seated(b): return b.get("veh") not in (None, "0x00000000", "0")


def _hx(s):
    try: return int(str(s), 16)
    except (TypeError, ValueError): return None


class SoloSwap:
    def __init__(self, ctx, crew, gunner=None):
        self.ctx, self.crew, self.gunner = ctx, crew, gunner
        self.jobs = {}; self.last = {}; self.seat_t = {}; self.n_log = 0
        self.key_ok = {}; self.key_fail = {}   # v59z181: vehicle template -> True once a seat change in place worked / failed tries
        self.reply = {}   # v59z182: bot -> last 'seat' reply from the DLL (consumed by _key_step)
        self.reply_t = {}   # s8t355: bot -> (wall time, last 'seat' reply) - kept (crew.seat_shift reads it; this handler is the only 'seat ' one)
        if hasattr(ctx, "on"): ctx.on("seat ", self._on_seat)

    def _on_seat(self, d):
        p = d.split()
        if len(p) > 1 and p[1].isdigit(): self.reply[int(p[1])] = d.strip(); self.reply_t[int(p[1])] = (time.time(), d.strip())

    def gun_seat(self, v):
        """v59z181: index (0 = driver) of the non-driver seat with the best gun"""
        seats = self.crew.seats(v) or []
        best = max(range(1, len(seats)), key=lambda k: max((self._wclass(w) for w in seats[k].get("weapons") or []), default=0), default=1)
        return best

    def key_allowed(self, v):
        n = (v.get("name") or "").lower()
        return self.key_ok.get(n) is not False and (self.key_ok.get(n) or self.key_fail.get(n, 0) < KEY_FAIL_MAX)

    # ---------- data ----------
    @staticmethod
    def _wclass(w):
        """0 = no shot (horn / none), 1 = machine gun, 2 = cannon / flak / artillery"""
        if not w or not w.get("projectile"): return 0
        nm = (str(w.get("name")) + " " + str(w.get("projectile"))).lower()
        if any(h in nm for h in _MG_HINTS) or (w.get("velocity") or 0.0) >= 900.0: return 1
        return 2

    def gun_better(self, v):
        """-> (best other-seat class, driver class) when a non-driver seat carries a better gun than the driver seat, else None"""
        seats = self.crew.seats(v) or []
        if len(seats) < 2: return None
        dc = max((self._wclass(w) for w in seats[0].get("weapons") or []), default=0)
        oc = max((self._wclass(w) for s in seats[1:] for w in s.get("weapons") or []), default=0)
        return (oc, dc) if oc > dc else None

    def alone(self, i, v):
        c = v.get("crew") or []
        a_ = len(c) == 1 and c[0] == i and not v.get("pcrew")
        gm_ = getattr(self.crew, "gap_mates", None)
        if a_ and gm_ is not None:   # s8t369 CREWGAP (rule above SOLOAPC_ON): a man whose row is missing for a moment is still aboard
            try: m_ = gm_(v, i, time.time())
            except Exception: m_ = None; self.ctx.inc("soloswap_alone_gap_exc")
            if m_:
                self.ctx.inc("soloswap_alone_gap")
                if self.ctx.rn("soloswap_alone_gap") <= 20: self._log(f"SOLOSWAP bot{i} {v.get('name')}: not alone - bot{m_[0]} row missing {m_[1]:.1f} s, last seated here")
                return False
        return a_

    # ---------- s8t333 mortar seats (rule at MORT_ON) ----------
    def ind_seat(self, v, k):
        """seat k of v is a mortar seat: its lowest elevation is IND_SEAT_EL or more (pitch data: negative = up)"""
        seats = self.crew.seats(v) or []
        if not (0 < k < len(seats)): return False
        p = seats[k].get("pitch") or {}
        try: lo, hi = sorted((-float(p["min"]), -float(p["max"])))
        except (KeyError, TypeError, ValueError): return False
        return lo >= IND_SEAT_EL and any(w.get("projectile") for w in seats[k].get("weapons") or [])
    def ind_window(self, v, k):
        """(min m, max m) a mortar seat reaches on level ground"""
        sk = (self.crew.seats(v) or [])[k]
        ws = [w for w in sk.get("weapons") or [] if w.get("velocity")]
        if not ws: return (IND_SEAT_MIN_M, 300.0)
        # s8t334 (FACT [V r334 analysis C]: 27 of 53 lone-driver hull turns were for enemies at 402-459 m while the gunner reaches ~360 m ('g 27.8') -
        # the window used 9.81 m/s2): the world's measured gravity (vehicles.rocket_g, as the gunner and engineer.py use it) x the shell's gravity_mod
        from .vehicles import rocket_g
        w = max(ws, key=lambda w_: w_["velocity"]); g = rocket_g(self.ctx) * max(0.1, float(w.get("gravity_mod") or 1.0)); vv = float(w["velocity"]) ** 2 / g
        lo = IND_SEAT_MIN_M
        try:
            p = sk.get("pitch") or {}; el_hi = max(-float(p["min"]), -float(p["max"])) - 0.5
            if 45.0 < el_hi < 90.0: lo = max(lo, vv * math.sin(math.radians(2.0 * el_hi)))
        except (KeyError, TypeError, ValueError): pass
        return (lo, min(IND_REACH_MAX, IND_REACH_F * vv))
    def mount(self, v):
        """(mount heading - hull heading, arc centre, arc half width) of the vehicle type's mortar seat: measured (gunner.ind_mount) or MORT_SEED, else None"""
        n = (v.get("name") or "").lower(); m = (getattr(self.gunner, "ind_mount", None) or {}).get(n)
        return m[:3] if m else MORT_SEED.get(n)
    def ind_enemy(self, v, k, t, now):
        """(distance, bearing) of the nearest known enemy inside the mortar seat's window, or None"""
        lo, hi = self.ind_window(v, k); best = None
        for e in self.crew.known_enemies(t, now, IND_MEM_S):
            if e[2] == "vehicle":
                ev = self.crew.veh.v.get(e[3])
                if ev is None or not occupied(ev) or ev.get("vtype") in _PLANE_VT: continue
            elif self.crew.plane_crew(e[3]): continue
            d = math.hypot(e[0] - v["x"], e[1] - v["z"])
            if lo <= d <= hi and (best is None or d < best[0]): best = (d, math.degrees(math.atan2(e[0] - v["x"], e[1] - v["z"])))
        return best
    def pax_to_gun(self, i, b, v, now):
        """s8t423 PAXGUN (rule at PAXGUN_ON): crew.passenger, once per (man, vehicle): a land vehicle with a real gun seat (vehicles.FAKE_PROJ
        dropped) and a free place -> a number-key job to it; the DLL's seat list says where he sits (cur = the gun seat: done, nothing sent)"""
        if not PAXGUN_ON or i in self.jobs or now - self.last.get(i, -1e9) < SOLO_COOL_S or not self.key_allowed(v): return False
        k_ = (i, v.get("root")); pg_ = self.__dict__.setdefault("paxgun", {})
        if k_ in pg_ or self.crew.role(v) not in PAXGUN_ROLES or self.crew.veh_wet(v): return False
        pg_[k_] = now
        seats = self.crew.seats(v) or []; k = self.gun_seat(v)
        if not (0 < k < len(seats)) or max((self._wclass(w) for w in seats[k].get("weapons") or []), default=0) <= 0: return False
        if len([c for c in v.get("crew") or []]) + len(v.get("pcrew") or []) >= len(seats): return False
        self._start(i, v, "gunner", "a passenger - to the free gun seat", now)
        J = self.jobs[i]; J["phase"] = "key"; J["pax"] = True; J["paxgun"] = True; J["seat0"] = (b.get("veh"), b.get("gun")); self.ctx.inc("soloswap_paxgun"); return True
    def pax_to_mortar(self, i, b, v, t, now):
        """crew.passenger: a man in a passenger seat of a standing vehicle with an empty mortar seat and an enemy in its window -> number key to it (True = a job started)"""
        if not MORT_ON or i in self.jobs or now - self.last.get(i, -1e9) < SOLO_COOL_S or (v.get("speed") or 0.0) > 1.0 or not self.key_allowed(v): return False
        k = self.gun_seat(v)
        if not self.ind_seat(v, k): return False
        cb = [c for c in v.get("crew") or [] if isinstance(c, int)]
        gs = getattr(self.gunner, "st", None) or {}
        if any(j in self.jobs for j in cb) or any((gs.get(j) or {}).get("ind") for j in cb if j != i): return False   # manned / someone on his way
        en = self.ind_enemy(v, k, t, now)
        if en is None: return False
        self._start(i, v, "gunner", f"passenger to the empty mortar seat, enemy {en[0]:.0f} m", now)
        J = self.jobs[i]; J["phase"] = "key"; J["pax"] = True; J["seat0"] = (b.get("veh"), b.get("gun")); self.ctx.inc("soloswap_pax_mortar"); return True

    def _log(self, msg):
        if self.n_log < 1200: self.n_log += 1; self.ctx.log(msg)

    # ---------- decisions ----------
    def _foes(self, v, t, now, rng):
        """distances (m) of the enemies within rng that are worth the gun seat (s8t436, rule at SOLOGUNSEE_ON)"""
        out = []; c = self.crew; fl_ = None
        for e in c.known_enemies(t, now, SOLO_SEEN_S):
            d = math.hypot(e[0] - v["x"], e[1] - v["z"])
            if d > rng: continue
            if SOLOGUNSEE_ON:
                ev = c.veh.v.get(e[3]) if e[2] == "vehicle" else (c.vehicle_of_bot(e[3]) if isinstance(e[3], int) else None)
                if e[2] == "vehicle" and (ev is None or not occupied(ev)): self.ctx.inc("soloswap_foe_empty"); continue
                if ev is not None and (ev.get("vtype") in _PLANE_VT or (c.data(ev).get("phys") or {}).get("heli")):
                    if fl_ is None:
                        try: fl_ = bool(c.flak_carrier((v.get("name") or "").lower()))
                        except Exception: fl_ = False
                    if not fl_: self.ctx.inc("soloswap_foe_air"); continue
            out.append(d)
        return out
    def _blind(self, i, v, now, near):
        """the last stint on this vehicle's gun saw nothing: no new one for SOLO_BLIND_BLOCK_S unless an enemy is close or the hull was hit"""
        if not SOLOGUNSEE_ON or now >= self.seat_t.get(("blind", v["root"]), -1e9) or (near and min(near) <= SOLO_CLOSE_M): return False
        hd_ = getattr(self.crew, "_hull_dmg", None)
        if hd_ is not None:
            try:
                if now - hd_(v, now) < SOLO_HIT_S: return False
            except Exception: self.ctx.inc("soloswap_hulldmg_exc")
        return True
    def want_gun(self, i, b, v, st, t, role, now, in_pos=False):
        """crew.drive (driver tick): -> True when the driver starts a swap to the gun seat now"""
        if i in self.jobs or role not in SOLO_ROLES or now - self.last.get(i, -1e9) < SOLO_COOL_S or not self.alone(i, v): return False
        if now - self.seat_t.setdefault((i, v["root"]), now) < 1.5: return False   # just seated
        gb = self.gun_better(v)
        if gb is None or self.crew.veh_wet(v) or i in getattr(self.crew, "exit_req", {}): return False
        if SOLOTYPEOFF_ON:   # s8t368 SOLOTYPEOFF: per vehicle, expiring
            efr_ = self.__dict__.setdefault("enter_fail_r", {}); r_ = efr_.get(v["root"])
            if r_ is not None and now - r_[1] > ENTER_FAIL_EXPIRE_S: efr_.pop(v["root"], None); self.ctx.inc("soloswap_enterfail_expire")
            elif r_ is not None and ENTER_FAIL_MAX and r_[0] >= ENTER_FAIL_MAX: self.ctx.inc("soloswap_type_off_root"); return False
        elif ENTER_FAIL_MAX and self.__dict__.setdefault("enter_fail", {}).get((v.get("name") or "").lower(), 0) >= ENTER_FAIL_MAX: self.ctx.inc("soloswap_type_off"); return False   # s8t335
        if (self.crew.veh.frac(v) or 1.0) < 0.25: return False
        if SOLOAPC_ON and role == "apc" and self._apc_threat(v, t, now): self.ctx.inc("soloswap_want_apcthreat"); return False   # s8t369 SOLOAPC: flee, not the gun
        if SOLOLANE_ON and role != "arty":   # s8t422 SOLOLANE: never stop for the gun at the head of a one-lane passage with a vehicle behind
            lb_ = self._lane_block(i, v)
            if lb_:
                self.ctx.inc("soloswap_lane_skip")
                if now - self.seat_t.get((i, "lane_log"), -1e9) > 10.0: self.seat_t[(i, "lane_log")] = now; self._log(f"SOLOSWAP bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): stays at the wheel - {lb_}")
                return False
        if WHEELCALL_ON:   # s8t435: one of ours comes through here / has just asked for the place
            lb_ = self._way_block(i, v, now, role != "arty")
            if lb_:
                self.ctx.inc("soloswap_way_skip")
                if now - self.seat_t.get((i, "lane_log"), -1e9) > 10.0: self.seat_t[(i, "lane_log")] = now; self._log(f"SOLOSWAP bot{i} {v.get('name')} at ({v['x']:.0f},{v['z']:.0f}): stays at the wheel - {lb_}")
                return False
        why = None
        k_ = self.gun_seat(v)
        if MORT_ON and role != "arty" and self.ind_seat(v, k_):   # s8t333: a mortar seat - an enemy in its window, the hull turned so he is in its arc
            if now < self.seat_t.get((i, "fblock", v["root"]), -1e9): return False   # s8t334: gave up turning this hull for the mortar
            if role == "apc" and st.get("mode") not in (None, "support"):   # s8t334 (FACT [V r334 C]: transport M4A1s took 428 s / 285 s to the windmill vs 55 s): as crew.mort_want
                self.seat_t.pop((i, "face"), None); self.ctx.inc("soloswap_mortar_mode_skip"); return False
            en = self.ind_enemy(v, k_, t, now)
            if en is None: self.seat_t.pop((i, "face"), None); return False
            mo = self.mount(v)
            if mo is not None:
                need = (en[1] - mo[0] - mo[1] + 180.0) % 360.0 - 180.0; fz_ = v.get("fz"); hull = math.degrees(math.atan2(v.get("fx") or 0.0, 1.0 if fz_ is None else fz_))
                off_ = abs((need - hull + 180.0) % 360.0 - 180.0) > max(5.0, mo[2] - MORT_ALIGN_PAD)   # s8t334: the enemy well inside the arc (was arc - 8: 'tgt -' at -20..-23 of +-25)
                if off_ and self.crew.in_lane(v["x"], v["z"], hull):   # s8t334 (FACT [V r334 C 19:35:42-19:36:11]: a mortar face on the Foy bridge held a gmc 25 s): no turning in a narrow lane
                    self.seat_t.pop((i, "face"), None); self.ctx.inc("soloswap_mortar_lane_skip"); return False
                if off_ or (v.get("speed") or 0.0) > 1.0:   # review [12]: turned but still rolling -> the halt holds (mort_face) until it stands
                    f0_ = self.seat_t.get((i, "face"))
                    if f0_ is not None and (self.seat_t.get((i, "face_r")) != v["root"] or now - self.seat_t.get((i, "face_t"), -1e9) > 1.0):
                        f0_ = None; self.ctx.inc("soloswap_mortar_face_stale")   # s8t334 review: an interrupted turn does not count toward the give-up
                    if f0_ is None:
                        self.seat_t[(i, "face")] = now; self.seat_t[(i, "face_r")] = v["root"]; st["face_for"] = None   # s8t334: crew restarts its face budget for this turn
                        self._log(f"SOLOSWAP bot{i} {v.get('name')}: turns the hull to {need:.0f} for the mortar (enemy {en[0]:.0f} m at {en[1]:.0f}, mount {mo[0]:+.0f})" if off_ else
                                  f"SOLOSWAP bot{i} {v.get('name')}: stops for the mortar (enemy {en[0]:.0f} m at {en[1]:.0f})")
                    elif now - f0_ > FACE_GIVEUP_S:   # review [8]: the hull does not come round / does not stop -> drive on (SOLO_COOL_S)
                        self.seat_t.pop((i, "face"), None); self.last[i] = now; self.seat_t[(i, "fblock", v["root"])] = now + SOLO_COOL_S + FACE_GIVEUP_BLOCK_S; self.ctx.inc("soloswap_mortar_face_giveup")   # s8t334: this vehicle's mortar blocked SOLO_COOL_S + FACE_GIVEUP_BLOCK_S (review: per vehicle)
                        self._log(f"SOLOSWAP bot{i} {v.get('name')}: gives up turning for the mortar after {FACE_GIVEUP_S:.0f} s (hull {hull:.0f}, wanted {need:.0f})"); return False
                    self.seat_t[(i, "face_t")] = now; st["mort_face"] = (need, now); self.ctx.inc("soloswap_mortar_face" if off_ else "soloswap_mortar_face_roll")
                    return "face"
            if (v.get("speed") or 0.0) > 1.0: return False
            self.seat_t.pop((i, "face"), None); self._start(i, v, "gunner", f"mortar: enemy {en[0]:.0f} m", now); return True
        if role == "arty":
            fm_ = 60.0 if self.crew.vstate(v).get("arty_stand") else SOLO_ARTY_FLEE_M   # s8t311: a gun that stands at its refuge fires on until 60 m
            if in_pos and not any(math.hypot(e[0] - v["x"], e[1] - v["z"]) < fm_ for e in self.crew.known_enemies(t, now)): why = "at its battery"
        else:
            rng = SOLO_ENGAGE_M if gb[0] >= 2 else 150.0
            near = self._foes(v, t, now, rng)
            if near and self._blind(i, v, now, near): self.ctx.inc("soloswap_blind_skip"); return False   # s8t436
            if near: why = f"enemy {min(near):.0f} m"
        if why is None: return False
        self._start(i, v, "gunner", why, now); return True

    def check_back(self, i, b, now):
        """gun_tick (a seated non-driver): -> True while a swap job runs (the caller skips its gun code); may start gunner -> driver"""
        if i in self.jobs:
            if self.jobs[i]["phase"] == "stop": return False   # the driver brakes first: crew.drive runs it (stop_tick)
            return self.step(i, b, now)
        v = self.crew.vehicle_of_bot(i)
        if v is None or str(b.get("veh")) == str(v.get("root")) or _hx(b.get("veh")) == _hx(v.get("root")): return False
        if WHEELCALL_ON and self._called(i, v, now): self.ctx.inc("soloswap_wheelcall"); self._start(i, v, "driver", "in the way of one of ours, nobody at the wheel", now); return self.step(i, b, now)   # s8t435
        if PAXGUN_ON and self.crew.driver_of(v) is not None and self.pax_to_gun(i, b, v, now): return self.step(i, b, now)   # s8t423 PAXGUN
        role = self.crew.role(v)
        if role not in SOLO_ROLES or self.crew.driver_of(v) is not None or now - self.last.get(i, -1e9) < SOLO_COOL_S: return False
        if WETWHEEL_ON and self.crew.veh_wet(v):   # s8t447 WETWHEEL (rule at WETWHEEL_ON)
            cb_ = sorted(c for c in (v.get("crew") or []) if isinstance(c, int)); h_ = "H" in (v.get("crew") or [])
            if not cb_ or cb_[0] != i or any(c in self.jobs for c in cb_) or self.crew.person_drives(v) or (h_ and (v.get("speed") or 0.0) > 0.5): return False
            t0 = self.seat_t.setdefault((i, v["root"]), now)
            if now - t0 < (WET_WHEEL_H_S if h_ else WET_WHEEL_S): return False
            self.ctx.inc("soloswap_wetwheel"); self._start(i, v, "driver", f"afloat with no driver, {len(cb_)} aboard", now); return self.step(i, b, now)
        if not self.alone(i, v):
            # s8t423 PAXWHEEL (USER 2026-12-11: 'bots sitting idle in jeeps in the passenger seat. In those cases, they should get in the driver
            # seat or get out'): a driverless, stopped vehicle with several men aboard - the lowest-numbered bot takes the wheel by number key
            # once nothing was seen for PAXWHEEL_IDLE_S (the others keep their guns; VGUNLEAVE puts idle ones out)
            cb_ = sorted(c for c in (v.get("crew") or []) if isinstance(c, int))
            if not PAXWHEEL_ON or "H" in (v.get("crew") or []) or (v.get("speed") or 0.0) > 0.5 or not cb_ or cb_[0] != i or any(c in self.jobs for c in cb_) or self.crew.veh_wet(v): return False
            t0 = self.seat_t.setdefault((i, v["root"]), now); g = self.gunner; gs = (g.st.get(i) if g is not None and hasattr(g, "st") else None) or {}
            if now - t0 < SOLO_MIN_SEAT_S or now - max(gs.get("seen_t", -1e9), t0) <= PAXWHEEL_IDLE_S: return False
            self.ctx.inc("soloswap_paxwheel"); self._start(i, v, "driver", f"no driver, {len(cb_)} aboard, nothing seen for {PAXWHEEL_IDLE_S:.0f} s", now); return self.step(i, b, now)
        t0 = self.seat_t.setdefault((i, v["root"]), now)
        if now - t0 < SOLO_MIN_SEAT_S or self.crew.veh_wet(v): return False
        why = None
        if role == "arty":
            stv = self.crew.vstate(v); t_ = self.crew.team(i)
            if any(math.hypot(e[0] - v["x"], e[1] - v["z"]) < (60.0 if stv.get("arty_stand") else SOLO_ARTY_FLEE_M) for e in self.crew.known_enemies(t_, now)):
                if hasattr(self.crew, "arty_stays") and self.crew.arty_stays(v, t_, now): self.ctx.inc("soloswap_arty_stays"); return False   # s8t506 ARTYSTAYS (rule at crew.ARTYSTAYS_ON): nowhere to drive to
                why = "enemy close - drive off"
            elif now - max(stv.get("gun_t", -1e9), t0) > SOLO_ARTY_IDLE_S: why = f"no shot for {SOLO_ARTY_IDLE_S:.0f} s"
        else:
            g = self.gunner; gs = (g.st.get(i) if g is not None and hasattr(g, "st") else None) or {}
            lb_ = (self._lane_block(i, v) if SOLOLANE_ON else None) or (self._way_block(i, v, now) if WHEELCALL_ON else None)   # s8t422 SOLOLANE, s8t435: a lone gunner blocking a one-lane passage drives on first
            if lb_: why = f"blocks a narrow lane - {lb_}"; self.ctx.inc("soloswap_lane_back")
            elif SOLOSEAT_ON and self._stay_why(i, v, gs, now): self.ctx.inc("soloswap_stay_known"); return False   # s8t368 SOLOSEAT: want_gun's reason still holds
            elif now - max(gs.get("seen_t", -1e9), t0) > SOLO_IDLE_S: why = f"nothing seen for {SOLO_IDLE_S:.0f} s"
        if why is None: return False
        if SOLOGUNSEE_ON and role != "arty":   # s8t436: a stint with nothing seen blocks the next one
            sn_ = ((self.gunner.st.get(i) if self.gunner is not None and hasattr(self.gunner, "st") else None) or {}).get("seen_t", -1e9)
            if sn_ < t0: self.seat_t[("blind", v["root"])] = now + SOLO_BLIND_BLOCK_S; self.ctx.inc("soloswap_blind")
        self._start(i, v, "driver", why, now); return self.step(i, b, now)

    def _apc_threat(self, v, t, now):
        """s8t369 SOLOAPC: crew.apc_threat(v, t, now) is set (a tank / AT gun the half-track must flee from) -> True"""
        if not hasattr(self.crew, "apc_threat"): return False
        try: return self.crew.apc_threat(v, t, now) is not None
        except Exception: self.ctx.inc("soloswap_want_apc_exc"); return False
    def _called(self, i, v, now):
        """s8t435 WHEELCALL: v was asked for a driver in the last 3 s and i is the man for it: without a gun first, then the lowest number; after 3 s anyone"""
        q = (getattr(self.crew, "wheel_ask", None) or {}).get(v["root"])
        if q is None or now - q["t"] > 3.0 or self.crew.driver_of(v) is not None or now - self.last.get(i, -1e9) < 3.0 or self.crew.veh_wet(v): return False
        cb = [c for c in v.get("crew") or [] if isinstance(c, int)]
        if i not in cb or any(c in self.jobs for c in cb): return False
        B = self.ctx.bots; return now - q["t0"] > 3.0 or min(cb, key=lambda c: ((B.get(c) or {}).get("gun") is not None, c)) == i
    def _way_block(self, i, v, now, look=True):
        """s8t435 WHEELCALL -> why (str): v was asked for a driver in the last WHEELKEEP_S, or (look) the route of one of ours comes within WAY_NEAR_M of it in its next WAY_LOOK_M; else None"""
        c = self.crew; q = (getattr(c, "wheel_ask", None) or {}).get(v.get("root"))
        if q is not None and now - q["t"] < WHEELKEEP_S: return "one of ours was held up by it"
        gw = getattr(c, "gvw", None)
        if not look or gw is None or v.get("x") is None: return None
        t_ = c.team(i); x, z = v["x"], v["z"]; lb = getattr(getattr(c, "vdrv", None), "lb", None)
        if not (lb is not None and lb.near(x, z, WAY_LANE_M)):   # in the open he may fight: the others drive round him, one that cannot calls (FACT [sim s435a]: a Gaz69 ahead of a T54 never left the wheel in 2 min)
            fx, fz = v.get("fx") or 0.0, v.get("fz"); fz = 1.0 if fz is None else fz
            if lb is None or getattr(c, "vn", None) is None: return None
            if c.vdrv.fine is None: c.vdrv.map_()   # s8t444 FACT [V bf42brain.log 20:56:01, 5 CREW TypeError 'NoneType' not subscriptable]: no 1 m map chosen yet
            if sum(c.vdrv.span(x, z, fz, -fx, WAY_WIDE_M)) >= WAY_WIDE_M: return None
        for r_, ov in c.veh.v.items():
            if r_ == v.get("root") or ov.get("x") is None or abs(ov["x"] - x) > WAY_LOOK_M or abs(ov["z"] - z) > WAY_LOOK_M or not c.veh.alive(ov) or abs((ov.get("y") or 0.0) - (v.get("y") or 0.0)) > 5.0: continue
            dr_ = c.driver_of(ov)
            if dr_ is None or c.team(dr_) != t_: continue
            ln = gw.line_of(ov, WAY_LOOK_M)
            if ln is None: continue
            for (ax, az), (bx, bz) in zip(ln, ln[1:]):
                ex, ez = bx - ax, bz - az; L2 = ex * ex + ez * ez; f = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, ((x - ax) * ex + (z - az) * ez) / L2))
                if math.hypot(x - ax - ex * f, z - az - ez * f) < WAY_NEAR_M: return f"{ov.get('name')} (bot{dr_}) comes through here"
        return None
    def _lane_block(self, i, v):
        """s8t422 SOLOLANE (rule at SOLOLANE_ON) -> why (str) when v stands in a narrow lane (crew.in_lane) with an own crewed vehicle within
        SOLOLANE_NEAR_M on its level, else None"""
        if v.get("x") is None or v.get("z") is None: return None
        fz_ = v.get("fz"); hull = math.degrees(math.atan2(v.get("fx") or 0.0, 1.0 if fz_ is None else fz_))
        if not self.crew.in_lane(v["x"], v["z"], hull): return None
        t_ = self.crew.team(i)
        for ov in self.crew.veh.v.values():
            if ov.get("root") == v.get("root") or ov.get("x") is None or ov.get("z") is None or not self.crew.veh.alive(ov): continue
            d_ = math.hypot(ov["x"] - v["x"], ov["z"] - v["z"])
            if d_ > SOLOLANE_NEAR_M or abs((ov.get("y") or 0.0) - (v.get("y") or 0.0)) > 3.0: continue
            dr_ = self.crew.driver_of(ov)
            if dr_ is None or self.crew.team(dr_) != t_: continue
            return f"{ov.get('name')} (bot{dr_}) {d_:.0f} m away in a narrow lane"
        return None
    # ---------- s8t368 SOLOSEAT helpers (rule at SOLOSEAT_ON) ----------
    def _stay_why(self, i, v, gs, now):
        """-> why (str) a lone gunner stays on the gun: a known enemy within the gun's reach (as want_gun), a gunner target, a recent hull hit; else None"""
        t_ = self.crew.team(i)
        if self.crew.role(v) == "apc" and hasattr(self.crew, "apc_threat"):   # s8t368 review: a tank / AT gun the half-track must flee from -> the wheel (as before: no stay)
            try: th_ = self.crew.apc_threat(v, t_, now)
            except Exception: th_ = None; self.ctx.inc("soloswap_stay_apc_exc")
            if th_ is not None: self.ctx.inc("soloswap_stay_apcthreat"); return None
        if gs.get("tgt") is not None: return "target"
        gb = self.gun_better(v); rng = SOLO_ENGAGE_M if gb is not None and gb[0] >= 2 else 150.0
        if not (SOLOGUNSEE_ON and now - max(gs.get("seen_t", -1e9), self.seat_t.get((i, v["root"]), now)) > SOLO_BLIND_S) and self._foes(v, t_, now, rng): return "known enemy"   # s8t436: at most SOLO_BLIND_S without a seen target
        hd_ = getattr(self.crew, "_hull_dmg", None)
        if hd_ is not None:
            try:
                if now - hd_(v, now) < SOLO_HIT_S: return "hull hit"
            except Exception: self.ctx.inc("soloswap_hulldmg_exc")
        return None
    def _lim_match(self, b, J):
        """b's gun limits (yaw min/max, pitch min/max) are the job's target seat's (vehicles json), None = not known"""
        lim, gl = J.get("lim"), b.get("glim")
        if lim is None or gl is None: return None
        try: return all(abs(float(a) - float(c)) <= SOLO_LIM_TOL for a, c in zip(gl, lim))
        except (TypeError, ValueError): return None
    def _seat_done(self, b, J):
        """bot row b sits in the job's wanted seat of its vehicle while the crew list may lag: the driver seat = the vehicle root itself; a gunner seat = a
        non-root seat beside the vehicle whose gun limits are the target seat's (unknown limits: it has gun fields)"""
        if not _seated(b): return False
        rh, vh = _hx(J["root"]), _hx(b.get("veh"))
        W = self.crew.veh.v.get(J["root"])
        if W is not None and b.get("x") is not None and W.get("x") is not None and math.hypot(b["x"] - W["x"], b["z"] - W["z"]) > SOLO_NEAR_M: return False
        if J["want"] == "driver": return vh is not None and vh == rh
        if vh is None or vh == rh: return False
        if J.get("pax") and (b.get("veh"), b.get("gun")) == J.get("seat0"): return False
        m_ = self._lim_match(b, J)
        return m_ if m_ is not None else (J.get("lim") is None and b.get("glim") is not None and b.get("gun") is not None)
    def could_swap(self, i, v, t, now):
        """s8t368 (crew APCHITMOVE): -> True when the lone driver i of v is in a swap or want_gun would take him to the gun seat (non-mortar, non-artillery
        rule: the gun beats the driver seat's, a known enemy within its reach in SOLO_SEEN_S, no cool-down / switch-off); side-effect free"""
        if i in self.jobs: return True
        if now - self.last.get(i, -1e9) < SOLO_COOL_S or not self.alone(i, v): return False
        gb = self.gun_better(v)
        if gb is None or self.crew.veh_wet(v) or i in getattr(self.crew, "exit_req", {}) or (self.crew.veh.frac(v) or 1.0) < 0.25: return False
        if MORT_ON and self.ind_seat(v, self.gun_seat(v)): return False   # a mortar seat has its own window / hull-turn rules
        if SOLOAPC_ON and self.crew.role(v) == "apc" and self._apc_threat(v, t, now): return False   # s8t369 SOLOAPC: as want_gun
        if WHEELCALL_ON and self._way_block(i, v, now, self.crew.role(v) != "arty"): return False   # s8t435 WHEELCALL: as want_gun
        if SOLOTYPEOFF_ON:
            r_ = (self.__dict__.get("enter_fail_r") or {}).get(v["root"])
            if r_ is not None and ENTER_FAIL_MAX and r_[0] >= ENTER_FAIL_MAX and now - r_[1] <= ENTER_FAIL_EXPIRE_S: return False
        elif ENTER_FAIL_MAX and (self.__dict__.get("enter_fail") or {}).get((v.get("name") or "").lower(), 0) >= ENTER_FAIL_MAX: return False
        rng = SOLO_ENGAGE_M if gb[0] >= 2 else 150.0
        near = self._foes(v, t, now, rng); return bool(near) and not self._blind(i, v, now, near)
    def busy(self, i, now):
        """bot i is in a running seat swap job started less than SOLO_BUSY_MAX_S ago (gunuse / spawnsel: no free man, not dead)"""
        J = self.jobs.get(i)
        return J is not None and now - J.get("ts", J["t0"]) < SOLO_BUSY_MAX_S
    def row_lost(self, i, now):
        """s8t368 review (SOLOSEAT): -> the time of bot i's last row in his swap job (step's t_row, else the job start) when his row has been missing over
        SOLO_DEAD_GAP_S (a DLL relink gap lasts at most SOLO_KEY_ROW_S - longer = dead), else None"""
        J = self.jobs.get(i)
        if J is None: return None
        tr_ = J.get("t_row", J.get("ts", J["t0"]))
        return tr_ if now - tr_ > SOLO_DEAD_GAP_S else None

    # ---------- job ----------
    def stop_tick(self, i, v, now):
        """crew.drive while a driver's job is in phase 'stop': -> throttle to brake with (reverse against the motion), or None once the vehicle is
        below SOLO_STOP_V (or SOLO_STOP_S passed) - then the exit begins. FACT [V sim run300_v180_64 01:43:14]: bot14 left an R75 rolling at 7.9 m/s,
        the jeep coasted out of reach, 'gave up (timeout) in phase enter' [D]"""
        J = self.jobs.get(i)
        if J is None or J["phase"] != "stop": return None
        if (v.get("speed") or 0.0) > SOLO_STOP_V and now - J["t0"] < SOLO_STOP_S:
            fw = (v.get("vx") or 0.0) * (v.get("fx") or 0.0) + (v.get("vz") or 0.0) * (v.get("fz") or 0.0)
            return -1.0 if fw >= 0.0 else 1.0
        J["phase"] = "key" if J.get("use_key") else "exit"; J["t0"] = now; J["t_last"] = -1e9
        if SOLOSEAT_ON: J["gap"] = 0.0; J["t_row"] = now   # s8t368 SOLOSEAT: the key clock's row gap starts with the key phase
        return None
    def _start(self, i, v, want, why, now):
        uk = self.key_allowed(v)   # v59z182: the game's number-key seat change first ('seat' command)
        kidx = 0 if want == "driver" else self.gun_seat(v); seats = self.crew.seats(v) or []
        self.jobs[i] = dict(root=v["root"], name=v.get("name"), want=want, phase="stop" if want == "gunner" else ("key" if uk else "exit"),
                            t0=now, t_last=-1e9, t_exit=None, n=0, use_key=uk, key=None, kidx=kidx,
                            pco=(seats[kidx].get("pco") if kidx < len(seats) else None), sent=None, t_list=-1e9, switched=None)
        if SOLOSEAT_ON:   # s8t368 SOLOSEAT: job start time (busy), the target seat's gun limits as the DLL gives them (yaw min/max, pitch min/max), seat clock cleared
            J_ = self.jobs[i]; J_["ts"] = now; J_["lim"] = None; sk_ = (seats[kidx] if kidx < len(seats) else None) or {}
            try:
                yw_, pt_ = sk_.get("yaw") or {}, sk_.get("pitch") or {}
                if kidx > 0 and pt_: J_["lim"] = (float(yw_.get("min") or 0.0), float(yw_.get("max") or 0.0), float(pt_["min"]), float(pt_["max"]))
            except (KeyError, TypeError, ValueError): J_["lim"] = None
            self.seat_t.pop((i, v["root"]), None)
        self.reply.pop(i, None); self.last[i] = now; self.ctx.inc("soloswap_start_" + want)
        self._log(f"SOLOSWAP bot{i} alone in {v.get('name')}: to the {want} seat ({why})" + (" - number key in place" if uk else " - gets out and in"))
    def _key_fail(self, i, J, now, why):
        n = (J["name"] or "").lower()
        if SOLOTYPEOFF_ON and J.get("switched") is not None: self.ctx.inc("soloswap_key_switched_nofail")   # s8t368 SOLOTYPEOFF: the DLL did switch - no key failure for the type
        else:
            self.key_fail[n] = self.key_fail.get(n, 0) + 1; self.ctx.inc("soloswap_key_fail")
            if not self.key_ok.get(n) and self.key_fail[n] >= KEY_FAIL_MAX: self.key_ok[n] = False
        self._log(f"SOLOSWAP bot{i} {J['name']}: no seat change in place ({why}) - gets out and in"
                  + (" (no more in-place tries for this vehicle type)" if self.key_ok.get(n) is False else ""))
        J["phase"] = "exit"; J["t0"] = now; J["t_last"] = -1e9; return False
    def _taken(self, i, J, now, key):
        """v59z183: the wanted seat is held by someone (the crew list lagged). FACT [V bf42brain.log 11:04:32]: bot43 FlakPanzer 'key 1 seat
        occupied' -> got out and in and ended in the gunner seat again (soloswap_wrong_seat) - nothing to swap: the job ends, the bot stays [D]"""
        self.jobs.pop(i, None); self.seat_t[(i, J["root"])] = now; self.ctx.inc("soloswap_taken")
        self._log(f"SOLOSWAP bot{i} {J['name']}: the {J['want']} seat (key {key}) is taken - stays put"); return True
    def _key_step(self, i, b, J, now):
        """v59z182: phase 'key' (still seated): 'seat i 0' lists the positions, 'seat i <key>' switches (DLL v105h); after SOLO_KEY_S -> exit + enter"""
        rh = _hx(J["root"]); vh = _hx(b.get("veh")); n = (J["name"] or "").lower()
        if not _seated(b): J["phase"] = "enter"; J["t_exit"] = now; J["t_last"] = -1e9; return False   # out of the vehicle meanwhile -> the walk-in path
        Wb = self.crew.vehicle_of_bot(i)
        now_drv = vh is not None and vh == rh
        if Wb is not None and Wb.get("root") == J["root"] and now_drv == (J["want"] == "driver") and J["sent"] is not None \
                and (not J.get("pax") or (b.get("veh"), b.get("gun")) != J.get("seat0")):   # review [10]: a passenger is in a non-driver seat already - done once his seat changed
            self.jobs.pop(i, None); self.seat_t[(i, J["root"])] = now; self.key_ok[n] = True
            self.ctx.inc("soloswap_done"); self.ctx.inc("soloswap_key_done")
            self._log(f"SOLOSWAP bot{i} in the {J['name']} {J['want']} seat by number key {J['key']} {now - J['t0']:.1f} s after the start - no dismount"); return True
        rep = self.reply.pop(i, None)
        if rep is not None:
            if J["sent"] is None and " seats" in rep and " err" not in rep:
                pos = re.findall(r" (\d):(free|occ|\?):(\S+)", rep)
                pco = (J.get("pco") or "").lower()
                key = next((int(k) for k, o, nm in pos if pco and nm.lower() == pco), None)
                how = "seat name"
                if key is None: key = J["kidx"] + 1; how = "data order"
                if not any(int(k) == key for k, o, nm in pos): return self._key_fail(i, J, now, f"key {key} not among the positions {pos}")
                cu_ = re.search(r" cur (\d+)", rep)
                if J.get("paxgun") and cu_ and int(cu_.group(1)) == key:   # s8t423 PAXGUN: already at the gun
                    self.jobs.pop(i, None); self.seat_t[(i, J["root"])] = now; self.ctx.inc("soloswap_paxgun_already"); return True
                if any(int(k) == key and o == "occ" for k, o, nm in pos): return self._taken(i, J, now, key)
                J["key"] = key; J["sent"] = now; self.ctx.send(f"seat {i} {key}"); self.ctx.inc("soloswap_key_send")
                self._log(f"SOLOSWAP bot{i} {J['name']}: number key {key} ({how}; positions {' '.join(k + ':' + nm for k, o, nm in pos)})"); return False
            if J["sent"] is not None:
                if " switched" in rep or rep.endswith(" same"): J["switched"] = now; self.ctx.inc("soloswap_key_switched")
                elif rep.endswith(" occupied"): return self._taken(i, J, now, J["key"])
                elif " enter refused" in rep:
                    self._log(f"SOLOSWAP bot{i} {J['name']}: the seat change left it on foot ({rep[-40:]}) - walks in"); J["phase"] = "enter"; J["t_exit"] = now; J["t_last"] = -1e9; return False
                else: return self._key_fail(i, J, now, rep.split(" seats")[0][-30:] + " |" + rep[-30:])
            elif " err" in rep: return self._key_fail(i, J, now, rep[-40:])
        if SOLOSEAT_ON and Wb is None and J["switched"] is not None and J["sent"] is not None and self._seat_done(b, J):   # s8t368 SOLOSEAT: the DLL switched, the crew list lags
            self.jobs.pop(i, None); self.seat_t[(i, J["root"])] = now; self.key_ok[n] = True
            self.ctx.inc("soloswap_done"); self.ctx.inc("soloswap_key_done_reply")
            self._log(f"SOLOSWAP bot{i} in the {J['name']} {J['want']} seat by number key {J['key']} (DLL reply; crew list lagging) {now - J['t0']:.1f} s after the start"); return True
        if now - J["t0"] - (J.get("gap", 0.0) if SOLOSEAT_ON else 0.0) > SOLO_KEY_S:   # s8t368 SOLOSEAT: not while his row was missing (J['gap'], at most SOLO_KEY_ROW_S)
            return self._key_fail(i, J, now, "the seat did not change" if J["switched"] else ("no reply from the DLL" if J["sent"] is None else "no switch reply"))
        if J["sent"] is None and now - J["t_list"] >= KEY_LIST_EVERY_S:
            J["t_list"] = now; J["n"] += 1; self.ctx.send(f"seat {i} 0")
        return False

    def step(self, i, b, now):
        """-> True while bot i is in a swap (this module drives it: on foot, or still in the old seat)"""
        J = self.jobs.get(i)
        if J is None: return False
        if SOLOSEAT_ON:   # s8t368 SOLOSEAT: step runs only for a bot with a row - a longer gap since the last call = his row was missing (the key clock stops)
            tr_ = J.get("t_row")
            W0_ = self.crew.veh.v.get(J["root"])
            far_ = W0_ is None or b.get("x") is None or W0_.get("x") is None or math.hypot(b["x"] - W0_["x"], b["z"] - W0_["z"]) > SOLO_NEAR_M
            if tr_ is not None and now - tr_ > SOLO_DEAD_GAP_S and (not _seated(b) or far_):
                # s8t368 review: his row was gone longer than a relink gap and he is back on foot / seated elsewhere = died, respawned - no failure counted
                self.jobs.pop(i, None); self.seat_t[(i, J["root"])] = now; self.ctx.inc("soloswap_rowgap_drop")
                self._log(f"SOLOSWAP bot{i} {J['name']}: his row was missing {now - tr_:.0f} s in phase {J['phase']} (died) - job dropped"); return False
            if tr_ is not None and now - tr_ > SOLO_ROW_GAP_S:
                add_ = min(now - tr_, SOLO_KEY_ROW_S - J.get("gap", 0.0))
                if add_ > 0.0: J["gap"] = J.get("gap", 0.0) + add_; self.ctx.inc("soloswap_key_rowgap")
            J["t_row"] = now
        W = self.crew.veh.v.get(J["root"])
        if W is None or not self.crew.veh.alive(W) or now - J["t0"] > SOLO_JOB_S:
            self.jobs.pop(i, None)
            if SOLOSEAT_ON: self.seat_t[(i, J["root"])] = now; self.ctx.inc("soloswap_seat_clock")   # s8t368 SOLOSEAT: the seat clock runs from the job's end
            if SOLOSEAT_ON and W is not None and self.crew.veh.alive(W) and self._seat_done(b, J):   # s8t368 SOLOSEAT: in the wanted seat after all (crew list lagging) - done late
                self.ctx.inc("soloswap_done"); self.ctx.inc("soloswap_enter_late_done")
                self._log(f"SOLOSWAP bot{i} in the {J['name']} {J['want']} seat at the timeout (phase {J['phase']}, crew list lagging) - done late"); return False
            self.ctx.inc("soloswap_fail")
            if SOLOTYPEOFF_ON:   # s8t368 SOLOTYPEOFF: only a walk-in that left him on foot / in another vehicle counts, per vehicle, expiring
                if W is not None and J["phase"] == "enter" and J["want"] == "gunner":
                    Wo_ = self.crew.vehicle_of_bot(i) if _seated(b) else None
                    if not _seated(b) or (Wo_ is not None and Wo_.get("root") != J["root"]):
                        efr_ = self.__dict__.setdefault("enter_fail_r", {}); r_ = efr_.get(J["root"])
                        efr_[J["root"]] = [(r_[0] if r_ is not None and now - r_[1] <= ENTER_FAIL_EXPIRE_S else 0) + 1, now]; self.ctx.inc("soloswap_enterfail_count")
                    else: self.ctx.inc("soloswap_enterfail_skip")
            elif W is not None and J["phase"] == "enter" and J["want"] == "gunner":   # s8t335 (rule at ENTER_FAIL_MAX)
                ef_ = self.__dict__.setdefault("enter_fail", {}); n_ = (J["name"] or "").lower(); ef_[n_] = ef_.get(n_, 0) + 1
            self._log(f"SOLOSWAP bot{i} gave up ({'vehicle gone' if W is None else 'timeout'}) in phase {J['phase']} after {now - J['t0']:.1f} s"); return False
        rh = _hx(J["root"]); vh = _hx(b.get("veh"))
        if J["phase"] == "stop": return True   # braking in the driver seat (crew.drive -> stop_tick)
        if J["phase"] == "key":
            if self._key_step(i, b, J, now): return False   # done in place
            if J["phase"] == "key" or (J["phase"] == "enter" and _seated(b)): self.ctx.send(f"ctl {i} 0 0 300"); return True   # v59z182: left on foot by the DLL -> next state
            rh = _hx(J["root"]); vh = _hx(b.get("veh"))
        if J["phase"] == "exit":
            if _seated(b):
                if now - J["t_last"] >= EXIT_EVERY_S: J["t_last"] = now; self.ctx.send(f"use {i}"); self.ctx.inc("soloswap_exit_use")
                self.ctx.send(f"ctl {i} 0 0 300"); return True
            J["phase"] = "enter"; J["t_exit"] = now; J["t_last"] = -1e9
        # phase enter: on foot beside the vehicle -> the wanted seat
        if _seated(b):
            Wb = self.crew.vehicle_of_bot(i)
            if Wb is not None and Wb.get("root") == J["root"]:
                got = "driver" if vh is not None and vh == rh else "gunner"
                self.jobs.pop(i, None); self.seat_t[(i, J["root"])] = now
                self.ctx.inc("soloswap_done" if got == J["want"] else "soloswap_wrong_seat")
                self._log(f"SOLOSWAP bot{i} in the {J['name']} {got} seat {now - J['t0']:.1f} s after the start (wanted {J['want']})"); return False
            if Wb is None and SOLOSEAT_ON and self._seat_done(b, J) and (J["want"] == "driver" or self._lim_match(b, J)):   # s8t368 SOLOSEAT: the target seat by its gun limits / the root seat
                self.jobs.pop(i, None); self.seat_t[(i, J["root"])] = now; self.ctx.inc("soloswap_done"); self.ctx.inc("soloswap_enter_done_glim" if J["want"] == "gunner" else "soloswap_enter_done_root")
                self._log(f"SOLOSWAP bot{i} in the {J['name']} {J['want']} seat {now - J['t0']:.1f} s after the start (seat {'gun limits' if J['want'] == 'gunner' else 'handle'}; crew list lagging)"); return False
            if Wb is None: return True   # seated, the vehicle's crew list not updated yet (sim run300_v180_64: the job dropped silently here)
            if SOLOSEAT_ON: self.seat_t[(i, J["root"])] = now   # s8t368 SOLOSEAT: every job end sets the seat clock
            self.jobs.pop(i, None); self.ctx.inc("soloswap_fail"); self._log(f"SOLOSWAP bot{i} ended up in {Wb.get('name')} - not its {J['name']}"); return False
        if now - J["t_exit"] >= ENTER_AFTER_S and now - J["t_last"] >= ENTER_EVERY_S:
            J["t_last"] = now; J["n"] += 1; self.ctx.send(f"use {i} {J['root']} {J['want']}"); self.ctx.inc("soloswap_enter_use")
        self.ctx.send(f"ctl {i} 0 0 300"); return True
