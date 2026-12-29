"""BF42AI brain v52 (DLL v102) - step 6: vehicles for infantry, engineer kit, medic seek, grenades by heat (HANDOFF 2026-11-01).
Older header: BF42AI brain v29 (DLL v65): medics heal self + allies with the MedPack (medic.py; HOLD/PULSE fire sessions are measured).
v34 (DLL v72): perception - shots (DLL shot recorder) + footsteps + teammate sightings shared per team; soldiers without a native threat take the nearest remembered enemy (perception.py).
v33: side-peek cover (step out from a wall to fire, back to cover; fight.find_peek), strafe.txt switch, kills by shooter kind (ab.py).
v32 (DLL v71): fire on the move - MOVE to cover with a visible threat aims + fires (DLL mv: walk without turning), open-ground fights strafe 2.5 m.
v31b (DLL v69): fight aims at the LIVE threat in the DLL every frame and the DLL gates fire on its live error (A/B 14:53: 6 hits / 3822 shots vs moving native bots).
v31 (DLL v68): A/B test mode (brainlib/ab.py, brainteam.txt allies|axis|both|none; user 14:43) with per-team hits/deaths.
v30b: line of fire + aim height from the pose eye to the target chest; target body hit at the ray end = visible; medic heal cooldown 10 s after being shot.
v30 (DLL v67): aiming by the DLL every frame (fight.aim sends "aim i dx dz pitch ms"; user 14:13 aim too slow).
v29d (DLL v66): wlock 1 while the brain runs = native AI cannot press MenuSelect for infantry (nativesw 14:03: it re-selected the Panzershreck 0.1 s after a hand-back).
v29c: ctl hold 1000 ms (core.CTL_MS; 300 ms lapsed in slow loops -> native AI took over and changed items); non-firearm in hand at a fight -> firearm; heal target ban 20 s after no gain.
v29b: heal priority (user 13:38): hidden/idle -> heal; fighting from cover -> heal in the cover phase only if someone < 50 %, then fight again;
  in the open with the target visible -> fight; medic hit while healing -> back to the gun.
v25 (DLL v64): out of ammo -> other firearm, knife only within MELEE_M (fight.py).
v24 (DLL v64): pitch aim + tight aim gate, bursts from the spread model (fight.py).
v23 (DLL v64): item switching (items.py): AT kits fight soldiers with their pistol, vehicles with the AT weapon.
v22 (DLL v64): anti-armour weapons (data rule, weapons.py) never fire at soldiers (targets.py resolves the threat kind).
v21c (DLL v64): move.py resets stale stuck windows (false STUCK fix); FMOVE timeout = distance/speed+2 s, cap 15 s.
v21 (DLL v64): driven bots get their physics woken every movement tick (rigid body sleep counter, move.py) - fixes STUCK.
v20: lift experiment (failed, removed).
v19: weapon ranges ON, held fire, weapon prefetch. v17: spot search skips spots within SPACING_M (2.5 m) of another bot or its move target (user: bots bunched).
v16 (DLL v56): cover = blocker within COVER_NEAR_M (3 m) of the spot and not a soldier body; poses are written back
to stand before a bot is released; 'python bf42brain.py <secs>' stops by itself and runs the cleanup (the agent's terminate() is a hard
kill on Windows, so v15's finally block never ran: DLL cover stayed OFF and bots kept their last pose).
v15 (DLL v56): firing spots use crouch OR prone cover (fire stand/crouch, cover crouch/prone).
v14 (DLL v56): fight from cover - FMOVE to a spot with standing LOS + crouched cover, then stand/crouch cycle.
v13 (DLL v55): same behaviour as v12, split into modules (brainlib/):
  core.py    bridge to the DLL + shared state      cover.py  exposure + hidden-spot search (own rays)
  move.py    steering + stuck diagnostics          fight.py  FIGHT / engage / fire + reload control
  weapons.py stats-based engagement ranges per weapon template (game/mod values; unknown until the DLL reports them)
History: v7 Python cover, v8 native plan paused for ctl bots (nplan), v11 engage, v12 FIGHT. See HANDOFF.md.
Run while the game runs: python bf42brain.py
"""
import json, math, os, random, sys, time, traceback
# s8t498 ONEBLAS [V 2026-12-22, 16 threads: 'import numpy' reserves 499 MB, 17 MB with one math thread; 14 map build helpers = 7 GB of page file on C:, the guard
# ended a build at 3.8 GB free]: numpy's math library keeps ~30 MB per processor thread that nothing here uses. Set before numpy loads; map / mod builds inherit it
for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"): os.environ.setdefault(_k, "1")
_T_PROC442 = time.time()   # s8t442 STARTTIME line
import brainlib.switches as _sw   # v59z44: one annotated switch file (switches.txt)
from brainlib import logthread   # s8t498 LOGTHREAD: logthread.sync(ctx.logf) before the log is read, moved or the brain ends
import brainlib.taxisim as taxisim   # s8t422 TAXI2: the human's taxi demos (human_taxi_save)
from brainlib.core import Ctx, HERE, wrap, aim_hd   # v49h: aim_hd for the reaction metric
from brainlib.weapons import Weapons, dev_defaults as _dev_defaults
from brainlib.cover import plan_cover, CoverJobs, PENDING as COVER_PENDING
import brainlib.cover as cover_mod   # v59z93: ASYNC switch for the under-fire cover search
from brainlib.move import Mover
from brainlib.fight import Fighter, FMOVE_CAP_S, PERC_RETRY_S
from brainlib.items import Items
from brainlib.hits import Hits
from brainlib.health import Health
from brainlib.medic import Medic
from brainlib.ab import AB
from brainlib.perception import Perception
from brainlib.human import Human

# v59z100 RAY PACING (USER Market Garden test 6: 'I've started to notice some stutters / frame rate drops ... please optimize'). FACTS [V test 6
# BF42AI.log, 21 DLLCOST windows of 10 s during play]: the game's state interval was 33.3 ms on average, its maximum 36-38 ms in the 8 windows
# whose worst command batch took under 3 ms and 40-45 ms in the 13 windows where a batch ran into the DLL's 6 ms frame budget (267 frames
# deferred); rays are the largest item (98-381 ms of 288-602 ms of command time per window; one ray up to 0.75 ms). The brain sent all rays of a
# tick in one burst (up to RAY_FLUSH_MAX 64, 38 on average). Command volume itself did not grow (tests 4 / 5 / 6: 4378 / 4317 / 3945 per s).
# NOW [D]: half the burst at the end of the tick, the other half after the next state packet = one game frame later. Same rays per second.
RAY_HALF = 32
PUMP_CAP_S = 0.05   # v48o: loop syncs to the DLL's per-frame state packet (DLL v96), wait at most this long
PUMP_S = 0.015   # v36s (user 23:12: ticks 100 ms quicker): packet wait per loop 60 -> 15 ms (S packets come every 50 ms)
PLAN_PER_LOOP, REPLAN_S, HOLD_S = 8, 1.0, 5.0   # v36r: 3 -> 8 (run 23:02: all 69 IDLE cases = a bot SEEING an enemy left unplanned at planned=3)
MOVE_REPLAN_S = 10.0   # v36j DESIGN
ADVANCE_SLACK_M = 5.0  # v36o DESIGN: close in only when farther than the weapon's falloff start + this
HEARD_ENGAGE_M = 30.0  # v36m DESIGN: an enemy only heard / reported (not seen by this bot < 1 s) is engaged only within this distance
# v59z210 UNSEEN ENEMY ABOVE (USER 2026-11-29 Omaha test 20:32: 'Allied bots still loiter on the beach at the base of the bluffs a bit too long'). FACTS [V
# bf42brain.log + replay_20261129-203205, session scratchpad rep_loiter.py / rep_above.py]: after the beach fell 21-34 Allied soldiers stood on it in
# every 30 s window up to 8 min; 263 died on it - 108 walking, 37 FIGHT, 37 holding, 33 hunting the mortar; 272 Allied FIGHT starts were 'perceived
# enemy (heard / team report)' (an enemy within HEARD_ENGAGE_M horizontally, not seen: the bot hunts a spot that sees it - 'HUNT target 18 at 27 m: no
# spot within 16 m sees it' - or stands to fire); of the Axis soldiers within 30 m horizontally of an Allied man on the beach, 210 of 230 one-second
# samples had one 6 m or more ABOVE him (the bluff edge, the bunkers). RULE [D]: an enemy only heard / reported that stands PERC_ABOVE_DY or more above
# the bot and farther than PERC_ABOVE_NEAR_M horizontally starts no fight and does not stop a walk - from below it cannot be seen; the walk goes on
# v59z211 (USER 2026-11-29 test 21:25, pic 1: 'Bots seem to target enemies they cannot see ... in the bunkers they crouch and aim at the ceiling, creating
# a bottleneck'; pic 5: two bots 'targeted bots they couldn't hit who were atop the bunker, and stopped moving'). FACTS [V replay_20261129-212530,
# session scratchpad rep_stillbunk.py]: when an Axis soldier was within 25 m of a still-standing Allied man in / at a bunker he was above him in 436 of
# 492 soldier-seconds; a bunker storey is ~3.8 m (36.5 -> 40.3) - under the 6 m rule; 45 Allied 'perceived ...; point-blank, in place' fights (fight.py
# CLOSE_FIGHT_M counts metres across, not floors). NOW: one storey (2.5 m) above, at any distance across
PERC_ABOVE_DY, PERC_ABOVE_NEAR_M = 2.5, 0.0
perc_above_log = {}   # (bot, enemy) -> time of its last PERCABOVE line
def _perc_above(i, b):
    t_ = b.get("t")
    if not t_ or b.get("y") is None: return False
    if t_[1] - b["y"] < PERC_ABOVE_DY or math.hypot(t_[0] - b["x"], t_[2] - b["z"]) <= PERC_ABOVE_NEAR_M: return False
    ctx.inc("perc_above_skip"); k_ = (i, b.get("tb")); lt_ = perc_above_log.get(k_)
    if lt_ is not None and time.time() - lt_ < 10.0: return True   # one line per bot and enemy per 10 s (the walk asks every tick)
    perc_above_log[k_] = time.time(); ctx.inc("perc_above_new")
    if ctx.stats["perc_above_new"] <= 60 or ctx.stats["perc_above_new"] % 200 == 0:
        ctx.log(f"PERCABOVE bot{i} t{hits.team.get(i)}: unseen enemy {b.get('tb')} {t_[1] - b['y']:.1f} m above, {math.hypot(t_[0] - b['x'], t_[2] - b['z']):.0f} m away at ({t_[0]:.0f},{t_[2]:.0f}) - no fight, keeps going (#{ctx.stats['perc_above_skip']})")
    return True
# v36k (agreed with user 22:09): nativethreat.txt '0' = brain soldiers ignore the NATIVE AI's threat (run 21:56: all logged blocked fire rays
# were at native threats, median 58 m, behind objects; it also breaks the no-omniscience rule) and fight only what they see / hear / teammates
# report; the native AI still moves them when they have no fight. '1' (or no file) = v36j behaviour.
try: USE_NATIVE_THREAT = _sw.raw("nativethreat").strip() != "0"
except OSError: USE_NATIVE_THREAT = True

_T_START = time.time()   # v59t: brain start (STATUS 'start took')
def _autobrain_note(msg):   # v53m (DLL v102k auto-launch, USER 2026-11-01): one line per brain start in autobrain.log - the hidden console shows nothing
    try:
        with open(os.path.join(HERE, "autobrain.log"), "a") as f_: f_.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"pid {os.getpid()} argv {sys.argv[1:]} exe {sys.executable}: {msg}\n")
    except OSError: pass
def _status(msg, chat=None):   # v59t (USER 2026-11-05: a notice while the brain generates data - 'please do that is a good idea'): BF42AI\brain_status.txt
    # (overwritten at every stage: what the brain is doing and whether the bots wait for it) + a STATUS line in bf42brain.log
    try: open(os.path.join(HERE, "brain_status.txt"), "w").write(time.strftime("%H:%M:%S ") + f"brain pid {os.getpid()}: {msg}\n")
    except OSError: pass
    if "ctx" in globals():   # v59z26: the first call runs before ctx exists (was a swallowed NameError)
        try: ctx.log("STATUS " + msg)
        except Exception: pass
    if chat:   # v59u (USER: 'have a bot use the chat function ... to send the messages and updates'): DLL v103zg 'chat' -> the local chat line
        try:
            row = next((j for j, bj in sorted(ctx.bots.items()) if bj.get("kind") == 2), -1) if ctx.bots else -1
            ctx.send(f"chat {row} {chat}")
        except Exception: pass
    try:   # s8t370 BUILDNOTE (server developer: 'the map builder outlives the server' - detached by design): a running build is named in the status file
        key_ = (globals().get("LEVEL_INFO") or {}).get("key")
        lp_ = os.path.join(HERE, "Maps", key_, "build.lock") if key_ else None
        if lp_ and os.path.exists(lp_) and time.time() - os.path.getmtime(lp_) < 3 * 3600:
            pid_ = (open(lp_).read().split() or ["?"])[0]
            with open(os.path.join(HERE, "brain_status.txt"), "a") as f_:
                f_.write(f"  map build for {key_} running in the background (python pid {pid_}, Maps/{key_}/build.lock, log Maps/{key_}/build.log): it is "
                         f"detached on purpose and goes on after the game / server stops until it is done; ending that process only loses the build's progress\n")
    except Exception: pass
def _native_all(on, why):
    """s8t370 STEPASIDE (DLL v105v 'native'): 'native 1' hands every bot to the game's own AI - the brain is not going to play them (no map data
    this round, a map without capturable flags, a level it does not know); 'native 0' takes them back. Without it a brain that steps aside left
    the bots standing all round (the DLL zeroes every AI row's input, v103x). Switch stepaside 0 = never sent (bots stand, as before)."""
    try:
        if not _sw.flag("stepaside", True): return False
        ctx.send(f"native {1 if on else 0}"); ctx.pump(time.time() + 0.3)
        if globals().get("STARTWAIT") is not None: STARTWAIT.sent = bool(on)   # s8t456: said already - an objective round found later takes the bots back (recheck)
        ctx.log(f"STEPASIDE native {1 if on else 0}: {why}"); return True
    except Exception as e_:
        try: ctx.log(f"STEPASIDE native {1 if on else 0} not sent: {e_!r}")
        except Exception: pass
        return False
def _aside_idle(why, data_key=None):
    """s8t370 review (ASIDEIDLE): a brain that steps aside must not end the session's brain - the DLL launches ONE brain per game process (reload.py),
    so an exit on Coral Sea left every later map of the session without a brain. Now: 'native 1', then wait with the bots on the game's AI until the
    round's control points change (another map / mode; a failed first read - LIVE_N 0 by a timeout - heals the same way) or, with data_key, until
    that map's data is ready; then a fresh brain is started (reload.respawn, as slowreload) and this one stops. brainquit / no game for 60 s stop
    it. Only for an auto-launched brain (argv '0'); switch asideidle 0 = stop at once as before. Never returns."""
    if globals().get("STARTWAIT") is not None: STARTWAIT.done()   # s8t456
    if not _objmap(): _native_all(True, why)   # s8t379 OBJNONATIVE: never the game AI on an objective map
    try:
        if not _sw.flag("asideidle", True) or sys.argv[1:] != ["0"]: raise RuntimeError("no idle")
        from brainlib import level as _lva, reload as _rla, mapauto as _maa
    except Exception: logthread.sync(ctx.logf); sys.exit(0)
    def _sig():
        try: return sorted((round(x), round(z)) for x, z in _lva.live_cps(ctx, timeout=5.0))
        except Exception: return None
    s0 = _sig() or None; ctx.log(f"ASIDE {why}: waiting with the bots on the game's own AI for another round (live points {s0})"); logthread.sync(ctx.logf)
    while True:
        ctx.pump(time.time() + 10.0)
        if ctx.__dict__.get("quit_req"): ctx.log(f"ASIDE brainquit ({ctx.quit_req}) - stopping"); logthread.sync(ctx.logf); sys.exit(0)
        if time.time() - (getattr(ctx, "t_state", None) or time.time()) > 60.0: ctx.log("ASIDE no game state for 60 s - stopping"); logthread.sync(ctx.logf); sys.exit(0)
        new_ = None
        if data_key:
            try:
                if _maa.status(HERE, data_key, LEVEL_INFO)["fast"]: new_ = f"the map data of {data_key} is ready"
            except Exception: pass
        s = _sig() if new_ is None else None
        if new_ is None and s and s != s0:   # an empty / failed read never counts (between rounds, a flapping read); the same map again stays aside
            new_ = f"the round's control points changed ({len(s0 or [])} -> {len(s)})"
        if new_ is None: continue
        ctx.log(f"ASIDE {new_} - a fresh brain takes over"); logthread.sync(ctx.logf)
        try: _rla.respawn(__file__, sys.argv[1:], HERE, log=ctx.log)
        except Exception as e_: ctx.log(f"ASIDE fresh brain not started {e_!r}")
        logthread.sync(ctx.logf); sys.exit(0)
_status("starting - the bots stand still until the brain takes them (normally ~10 s)")   # (no chat yet: the socket is bound below)
# v59s TAKEOVER (USER 2026-11-05 s8t23: 'Cassino - the bots did not move after spawning'). FACT [V autobrain.log / bf42brain.log]: the Midway
# brain (23:16:52, 600 s life) was still running when the user changed map; the DLL's launch for Cassino (23:19:06) exited 'port 42421 in use';
# the Midway brain kept commanding (DLL v103x: no native AI while the brain is alive) with Midway's map -> frozen bots. Now the new brain asks
# the old one to stop ('brainquit' to its port) and retries the bind for TAKEOVER_S.
TAKEOVER_S = 60.0   # [D]; s8t345: 10 -> 60 s - an old brain inside a blocking start-up step (mod data rebuild up to ~30 s, a big map's load) reads the
# queued 'brainquit' only when it pumps again; with 10 s the new brain gave up first and the new map ran on the game's own AI (the old one then
# stopped too). A brain that answers takes over in under a second as before.
ctx = None; _t_to = time.time(); _asked = False
while ctx is None:
    try: ctx = Ctx()
    except OSError as e_:   # [D] core.Ctx binds 127.0.0.1:42421 - only one brain can own it; the old log is not touched (opened after the bind)
        if time.time() - _t_to > TAKEOVER_S:
            print(f"brain: port 42421 is still in use ({e_}) after asking the old brain to stop. Exiting.", flush=True); _autobrain_note(f"port 42421 in use ({e_}) - takeover failed, exit"); sys.exit(3)
        if not _asked:
            _asked = True; _autobrain_note(f"port 42421 in use ({e_}) - asking the running brain to stop (takeover)")
        try:
            import socket as _sk; _q = _sk.socket(_sk.AF_INET, _sk.SOCK_DGRAM); _q.sendto(f"brainquit {os.getpid()}".encode(), ("127.0.0.1", 42421)); _q.close()
        except OSError: pass
        time.sleep(0.5)
_autobrain_note("started")
# v59z343 PYBUNDLE GUARD (s8t452, USER 2026-12-16 'make sure my game runs with the bundled version of Python'). FACTS [V autobrain.log]: the
# games of 12-15 22:51 and 12-16 01:26 already ran BF42AI\python\python.exe (3.14.11), but the DLL v106r starts the switch's python.exe FIRST
# and the bundle only when the switch is empty or names none that runs, and the brain below filled an empty switch with whatever Python ran it
# - so an old switches.txt, or one brain started by 'py', would have put the installed Python back for good. NOW [D]: while BF42AI\python is
# there and runs numpy / scipy from pylib, the switch always names it ('off' kept; pybundle = 0 lets the switch choose another Python again).
_PYB = os.path.join(HERE, "python", "python.exe")
def _same_exe(a, b):
    try: return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except (TypeError, ValueError): return False
def _pyb_runs():
    if _same_exe(sys.executable, _PYB): return True
    import subprocess as _spb
    try: return _spb.run([_PYB, "-c", "import sys; sys.path.append(sys.argv[1]); import numpy, scipy", os.path.join(HERE, "pylib")],
                         capture_output=True, timeout=60, creationflags=0x08000000).returncode == 0   # CREATE_NO_WINDOW
    except (OSError, ValueError, _spb.SubprocessError): return False
if _sw.has("autobrain_python"):   # v59z44: switches.txt 'autobrain_python' (the python.exe the DLL launches) <- this interpreter when empty
    _abp = _sw.values()["autobrain_python"]
    if os.path.isfile(_PYB) and _sw.flag("pybundle", True) and _abp.lower() != "off" and not _same_exe(_abp, _PYB):
        if not _pyb_runs(): _autobrain_note(f"PYBUNDLE {_PYB} does not run numpy / scipy - switches.txt autobrain_python left at '{_abp}'")
        elif _sw.set_value("autobrain_python", _PYB): _autobrain_note(f"PYBUNDLE switches.txt autobrain_python <- {_PYB} (was '{_abp}')")
    elif not _abp and _sw.set_value("autobrain_python", sys.executable): _autobrain_note("switches.txt autobrain_python <- " + sys.executable)
else:
  try:   # v53m: fill line 1 of autobrain.txt (python.exe the DLL launches) with this interpreter when it is empty (s8t452: the bundle when it runs)
    _abf = os.path.join(HERE, "autobrain.txt"); _abl = open(_abf).read().splitlines()
    if _abl and not _abl[0].strip() or not _abl:
        _abx = _PYB if os.path.isfile(_PYB) and _pyb_runs() else sys.executable
        _abl = ([_abx] + _abl[1:]) if _abl else [_abx, "0"]; open(_abf, "w").write("\n".join(_abl) + "\n"); _autobrain_note("autobrain.txt line 1 <- " + _abx)
  except OSError: pass
if os.path.isfile(_PYB) and not _same_exe(sys.executable, _PYB):
    _autobrain_note(f"PYBUNDLE this brain runs on {sys.executable}, not the bundled {_PYB}")
    ctx.log(f"PYBUNDLE this brain runs on {sys.executable} (Python {sys.version.split()[0]}), not the bundled {_PYB}")
weapons = Weapons(ctx); mover = Mover(ctx); fighter = Fighter(ctx, weapons)
ctx.mover = mover   # v41v: audit B3 detail reads mover.lastdrv
items = Items(ctx); weapons.items = items   # v23: item lists + switching
fighter.mover = mover                       # v25b: knife rush wakes physics like a move
hits = Hits(ctx, items)                     # v26: per-shooter hits (DLL v65 dmgp)
from brainlib.rounds import Rounds; rounds = Rounds(ctx, hits); rounds.items = items; fighter.rounds = rounds   # v39 (DLL v79): launch direction + impact point per round
health = Health(ctx, items); ctx.health = health; ctx.hits = hits   # v27: soldier hit points
if _sw.flag("housekeep", True):   # review s8t339 (brainlib/housekeep.py GUARD): the BF42AI learned files are checked before the first is read (blast_learned.json
    try:                           # just below); the map's own learned files once the level is known (housekeep.run further down)
        from brainlib import housekeep as _hk39r; _hk39r.guard(HERE, None, log=ctx.log)
    except Exception as e_: ctx.log(f"HOUSEKEEP failed {e_!r}")
from brainlib.blast import Blast; blast = Blast(ctx, hits, health, HERE); rounds.blast = blast   # v59z98: measured blast of main-gun rounds
medic = Medic(ctx, items, health, hits)            # v29: medics heal self + allies (MedPack)
ctx.medic = medic   # s8t498 MEDWALKKEEP: fight.at_hold asks it
from brainlib import drywalk, movekeep, planspin as _pspin, slotstuck, swimnet, wpwatch   # s8t498 DRYWALK, MOVEKEEP, SLOTSTUCK, SWIMNET, LEFTONCE, WPWATCH: who loses his walk order between two cycles
_wpw = wpwatch.Watch(ctx)
ab = AB(ctx, items, hits, health, HERE)              # v31: A/B test brain team vs native team (brainteam.txt)
perc = Perception(ctx, items, hits, ab)          # v34: hearing (shots, footsteps) + team-shared enemy memory
perc.use_native = USE_NATIVE_THREAT                  # v36k: teammates' native threats are no 'sight' reports either when off
human = Human(ctx); hits.human = human; perc.hum = human; perc.health = health; fighter.perc = perc; fighter.hits = hits; fighter.health = health
ctx.__dict__["perc"] = perc   # s8t446 GUNSHIP: heli.h_gunner reads the player's last shot
def _flag(name, default):   # v37e: A/B feature switches ('1'/'0' in BF42AI\<name>.txt)
    return _sw.flag(name, default)   # v59z44: switches.txt first, then the old <name>.txt
lease = None   # s8t479 (rules at brainlib/cmdlease.py, switch lease): which modules steer the same bot in the same loop - log only
if _flag("lease", True):
    try:
        from brainlib.cmdlease import Lease as _LS79; lease = _LS79(ctx)
    except Exception as e_: lease = None; ctx.log(f"LEASE start failed {e_!r}")
if os.name == "nt" and _flag("brainprio", True):
    # v59z100 [D, same USER request; no measurement says the brain takes processor time from the game - this only makes sure it cannot]: the
    # brain runs BELOW NORMAL priority, like its background map builds - where both want the same core, the game goes first
    try:
        import ctypes as _ct
        _k32 = _ct.windll.kernel32; _k32.GetCurrentProcess.restype = _ct.c_void_p; _k32.SetPriorityClass.argtypes = [_ct.c_void_p, _ct.c_uint]
        ctx.log("PRIORITY brain process below normal: " + ("set" if _k32.SetPriorityClass(_k32.GetCurrentProcess(), 0x00004000) else "refused by Windows"))
    except Exception as e: ctx.log(f"PRIORITY not set {e!r}")
if _flag("fastcore", True):   # s8t502 (facts in brainlib/fastcore.py): below normal priority without a window = Windows 11 runs it on the slow cores, 3 times slower
    try:
        from brainlib import fastcore as _fc; ctx.log(f"FASTCORE power throttling off: mask {_fc.full_speed()} (0 = this Windows has no such call), now {_fc.state()}")
    except Exception as e: ctx.log(f"FASTCORE not set {e!r}")
MAPAUTO_WAIT_S = 900.0   # [D] v55: wait this long for a new map's walking data (first time: numpy / scipy install + build) before leaving the round to the native AI
# s8t379 OBJNONATIVE (USER 2026-12-08: 'make sure the game AI is not running at all on Battle of Britain and Coral Sea despite earlier dialogue (no need
# to run it now that we made AI brain rules for objective maps)'). RULES [D]: on these maps (level key battle_of_britain / coral_sea, or any round
# found to be an objective round) no 'native 1' is ever sent - not while the map data builds (the bots wait), not when it is missing (the brain stops,
# bots stand), and an objective round whose targets could not be read is still played by the brain (carrier / empty target list) instead of the s8t370
# step-aside; the A/B modes (brainteam / abschedule) are forced to 'both' (no team on the game AI). Switch objnonative (0 = the s8t370 hand-overs).
OBJ_NONATIVE_KEYS = ("battle_of_britain", "coral_sea", "fh_bombing_the_reich-1943")   # s8t430 USER 2026-12-12: + Bombing the Reich ('like Battle of Britain')
def _objmap():
    return _flag("objnonative", True) and (str((globals().get("LEVEL_INFO") or {}).get("key") or "").lower() in OBJ_NONATIVE_KEYS or bool(globals().get("OBJ_ROUND")))
SECOND = None; _ra442 = []   # s8t442 SECONDCORE (switch secondcore): vehicle route searches and walking / danger maps on other processor cores (brainlib/secondcore.py)
try:
    from brainlib import secondcore as _secmod, readahead as _ramod
    if _flag("faststart", True): _ra442.append(_ramod.program(HERE))   # s8t442 READAHEAD: the files of the start read in while the brain waits for the game's first packets
    if not _flag("secondcore", True): pass
    elif (os.cpu_count() or 1) >= _secmod.CORES_MIN: SECOND = _secmod.SecondCore(ctx, HERE)
    else: ctx.log(f"SECONDCORE off: {os.cpu_count()} processors (from {_secmod.CORES_MIN} on)")
except Exception as e_: SECOND = None; ctx.log(f"SECONDCORE start failed {e_!r}")
STARTWAIT = None   # s8t456 (rules + facts at brainlib/startwait.py; switch startnative): the game's own AI plays while this brain's start takes long
try:
    from brainlib import startwait as _swt56
    from brainlib.core import DLL as _DLL56
    if _flag("startnative", True) and _flag("stepaside", True):
        STARTWAIT = _swt56.StartWait(ctx, HERE, _T_START, lambda: not _objmap(), lambda: (globals().get("LEVEL_INFO") or {}).get("key"), _DLL56, log=ctx.log)
except Exception as e_: STARTWAIT = None; ctx.log(f"STARTWAIT off: {e_!r}")
LEVEL_INFO = {}   # v55 (USER 2026-11-02: seamless on every map / mod): level + mod from the game itself (brainlib/level.py), data built if missing
if _flag("leveldetect", True):
    try:
        from brainlib import level as _lvmod, mapauto as _mapauto
        if STARTWAIT is not None: _lvmod.ON_SLOW = STARTWAIT.slow
        _status("finding the level from the game (the first start with a mod reads all its levels)"); LEVEL_INFO = _lvmod.detect(ctx, HERE, log=ctx.log)
        if STARTWAIT is not None: STARTWAIT.recheck()
        if LEVEL_INFO: _lvmod.mod_start(HERE, log=ctx.log)   # s8t456 MODGENBG: the mod's data beside the map data, not after it
        if LEVEL_INFO and _flag("mapauto", True) and not _mapauto.ensure(HERE, LEVEL_INFO, log=ctx.log):
            # no walking map yet: the bots keep the game's own AI while tools/mapbuild.py builds the FAST data (seconds to minutes; the first time
            # also numpy / scipy); as soon as it is there this brain carries on in the same round, else it leaves the round to the native AI
            ctx.log("MAPAUTO no walking map for this level yet - bots stay on the game's own AI until the map data is built"); _t_w = time.time()
            if _objmap(): ctx.log(f"OBJNONATIVE {LEVEL_INFO.get('key')}: no game AI while its map data is built - the bots wait")   # s8t379
            else: _native_all(True, f"no map data for {LEVEL_INFO.get('key')} yet - the game's own AI plays while it is built")   # s8t370 (the log line above was not true before: v103x zeroed them)
            _status(f"building the map data for {LEVEL_INFO.get('key')} (first launch of this map: seconds to minutes) - see Maps/{LEVEL_INFO.get('key')}/build.log",
                    chat=f"AI brain: building map data for {LEVEL_INFO.get('key')} (first launch) - " + ("bots wait" if _objmap() or not _flag("stepaside", True) else "the game's own AI plays meanwhile"))   # s8t456: what the bots really do
            while time.time() - _t_w < MAPAUTO_WAIT_S:
                ctx.pump(time.time() + 1.0)
                if ctx.__dict__.get("quit_req") and _flag("mapwaitquit", True):
                    # s8t345 (switch mapwaitquit; DISCUSS_WITH_BURD section 12.3): this loop pumped packets but never looked at quit_req, so a new brain
                    # (map change / relaunch while the first build of a map ran) could not take over: it gave up after TAKEOVER_S and its map stayed on
                    # the game's own AI. The build itself is a separate process and goes on.
                    ctx.log(f"BRAINQUIT: {ctx.quit_req} while waiting for the map data - stopping (the map build goes on in the background)")
                    _autobrain_note(f"stopped for a new brain ({ctx.quit_req}) while waiting for map {LEVEL_INFO['key']}"); _status("handed over to a new brain")
                    logthread.sync(ctx.logf); sys.exit(0)
                if _mapauto.status(HERE, LEVEL_INFO["key"], LEVEL_INFO)["fast"]: break
                if not _mapauto.running(HERE, LEVEL_INFO["key"]) and time.time() - _t_w > 20.0: break
            if not _mapauto.status(HERE, LEVEL_INFO["key"], LEVEL_INFO)["fast"]:
                ctx.log(f"MAPAUTO map data not ready after {time.time() - _t_w:.0f} s - this round stays with the native AI (see Maps/{LEVEL_INFO['key']}/build.log)")
                if _objmap(): ctx.log(f"OBJNONATIVE {LEVEL_INFO['key']}: no map data this round and no game AI on this map - the bots stand")   # s8t379
                else: _native_all(True, "no map data this round - the game's own AI plays it")
                _autobrain_note(f"map {LEVEL_INFO['key']} has no data yet - " + ("bots stand (objnonative)" if _objmap() else "native AI this round")); logthread.sync(ctx.logf); _aside_idle("no map data this round", data_key=LEVEL_INFO["key"])
            ctx.log(f"MAPAUTO map data ready after {time.time() - _t_w:.0f} s - the brain takes the bots")   # (no 'native 0' here - review s8t370: it would
            # zero every bot for the rest of the start-up, planes in the air included; the brain's first driving command ends native mode in the DLL)
        if not LEVEL_INFO and getattr(_lvmod, "LIVE_N", 0) > 0:
            # v59z88 (USER 2026-11-13, Market Garden. FACT [V bf42brain.log 12:18:55-12:40:04]: 'no level ... matches the live control points', then
            # the brain loaded the fallback level of switches.txt (n3dpre = Tobruk) - Tobruk's walking map on Market Garden, bots 'still 1223 s
            # ... plan None'): the game DID report control points and no level has them -> never another map's data; this brain stops
            ctx.log(f"LEVEL not recognised: the game reports {_lvmod.LIVE_N} control points that no level of the game folder has - the brain does not run on another map's data and stops (the fallback level of switches.txt is only for a game that reports no points)")
            _status("level not recognised - the brain is not running (see bf42brain.log, LEVEL lines)", chat="AI brain: level not recognised - not running this round")
            _native_all(True, "level not recognised - the game's own AI plays this round")
            _autobrain_note(f"level not recognised ({_lvmod.LIVE_N} live control points match no level) - brain stopped"); logthread.sync(ctx.logf); _aside_idle("level not recognised")
        # s8t370 OBJECTIVE MAPS (USER 2026-12-08: 'Coral Sea & Battle of Britain ... are objective maps where the goal is to blow up the objectives and
        # not cap any points' - not supported yet; server developer, for_burd/2_DETAIL.md question 4: Coral Sea reports no control points and the brain
        # ran on the fallback level's data; Battle of Britain's two bases cannot be taken and CAPTURABLE kept Stalingrad's names -> KeyError at start).
        # A round with NO control point at all, or whose map data marks none of this round's points capturable, is left to the game's own AI
        # ('native 1': it has single-player plans for the targets) and this brain stops. Switch objstepaside 0 = as before (fallback level / crash).
        _obj_why = None; OBJ_ROUND = None; OBJ_TARGETS = None   # s8t371: OBJ_ROUND = why this round is an objective round the brain plays
        if _flag("objstepaside", True):
            if not LEVEL_INFO and getattr(_lvmod, "LIVE_N", 0) == 0:   # review s8t370: a failed / timed-out read also gives 0 - read twice more first
                for _rt in range(2):
                    try: _live_rt = _lvmod.live_cps(ctx, timeout=10.0)
                    except Exception: _live_rt = []
                    if _live_rt: break
                if _live_rt:
                    ctx.log(f"OBJMAP the game reports {len(_live_rt)} control points on a second read - detecting the level again")
                    LEVEL_INFO = _lvmod.detect(ctx, HERE, log=ctx.log)
                    if not LEVEL_INFO: _obj_why = None; _aside_idle("level not recognised - the game's own AI plays this round")
                else: _obj_why = "the game reports no control points (a map without flags, e.g. Coral Sea)"
            elif LEVEL_INFO:
                try:
                    _vm70 = json.load(open(os.path.join(HERE, "Maps", LEVEL_INFO["key"], "vehicles.json")))
                    try: _vm70 = _lvmod.mode_view(_vm70)
                    except Exception: pass
                    if "cp_capturable" in _vm70 and not any((_vm70.get("cp_capturable") or {}).values()):
                        _obj_why = f"no control point of this round can be taken ({sorted((_vm70.get('cp_capturable') or {}))} - e.g. Battle of Britain: bases only, targets to destroy)"
                except (OSError, ValueError, KeyError, TypeError): pass
        if LEVEL_INFO and getattr(_lvmod, "LIVE_N", 0) == 0 and not _obj_why and _flag("objstepaside", True):   # s8t371: a level found by its vehicles (no point at all)
            _obj_why = "the game reports no control points (a map without flags, e.g. Coral Sea)"
        if not _obj_why and LEVEL_INFO and _objmap(): _obj_why = f"objective map {LEVEL_INFO.get('key')} (by name, objnonative)"   # s8t379: always an objective round
        if _obj_why and _flag("objmode", True) and LEVEL_INFO:
            # s8t371 OBJECTIVE MAPS (brainlib/objmode.py, rules there): the brain plays the round - targets from the level archives, else the carriers
            # (a no-point level found by its vehicles); nothing to play -> the step-aside below as in s8t370. Switch objmode 0 = step aside always.
            try:
                from brainlib import objmode as _om71
                OBJ_TARGETS = _om71.load(HERE, LEVEL_INFO, log=ctx.log)
            except Exception as e_: OBJ_TARGETS = None; ctx.log(f"OBJMODE targets failed {e_!r}")
            if OBJ_TARGETS or (OBJ_TARGETS is not None and getattr(_lvmod, "LIVE_N", 0) == 0):
                OBJ_ROUND = _obj_why
                ctx.log(f"OBJMODE {_obj_why}: the brain plays it - " + (f"{len(OBJ_TARGETS)} targets {[(t_['name'], t_['team']) for t_ in OBJ_TARGETS]}" if OBJ_TARGETS else "targets = each team's carriers"))
                _obj_why = None
        if _obj_why and LEVEL_INFO and _objmap():   # s8t379 OBJNONATIVE: the brain plays it anyway - never the s8t370 step-aside to the game AI
            OBJ_ROUND = _obj_why; OBJ_TARGETS = OBJ_TARGETS or []
            ctx.log(f"OBJNONATIVE {_obj_why}: targets not read - the brain plays it anyway ({len(OBJ_TARGETS)} targets, carriers / no-target fallback)"); _obj_why = None
        if _obj_why:
            ctx.log(f"OBJMAP {_obj_why}: objective maps are not played by the brain yet - the game's own AI plays this round, the brain stops")
            _status("objective map (no capturable flags) - the brain is not running, the game's own AI plays it", chat="AI brain: objective map - game AI this round")
            _native_all(True, "objective map - the game's own AI plays this round")
            _autobrain_note(f"objective map ({_obj_why}) - brain stopped, native AI this round"); logthread.sync(ctx.logf); _aside_idle("objective map")
    except SystemExit: raise
    except Exception as e_: ctx.log(f"LEVEL detection failed {e_!r} - falling back to n3dpre.txt")
if STARTWAIT is not None: STARTWAIT.recheck()   # s8t456: an objective round found by its points
MOD_BUSY = None   # s8t456 MODGENBG (rules at brainlib/level.py): (mod, time this brain loaded its data) when that data was still being made
if LEVEL_INFO:
    if _flag("faststart", True): _ra442.append(_ramod.level(HERE, LEVEL_INFO["key"]))   # s8t442
    import brainlib.nav3d as _n3pre; _n3pre.PRE = LEVEL_INFO["key"]   # the building map / spots / view distance follow the detected level
    try:   # v56 (USER stage 2: game data of every mod automatically): vehicles / weapons / guns of the running mod (tools/modgen.py)
        _status(f"checking the game data of mod {LEVEL_INFO.get('mod')} (a one-time rebuild after an update takes ~20-30 s) - the bots wait",
                chat=f"AI brain loading {LEVEL_INFO.get('key')} - bots wait (a data rebuild after an update can take 30 s)")
        def _tick56(s): ctx.pump(time.time() + s); return bool(ctx.__dict__.get("quit_req"))
        def _slow56():
            _status(f"making the game data of mod {LEVEL_INFO.get('mod')} (once, some minutes on a slow PC) - see modwork/{LEVEL_INFO.get('mod')}/modgen.log", chat=f"AI brain: making the data of {LEVEL_INFO.get('mod')} (once, can take minutes)")
            if STARTWAIT is not None: STARTWAIT.slow("the mod's game data is being made")
        _t_md = time.time(); _md56 = _lvmod.ensure_mod_data(HERE, log=ctx.log, tick=_tick56, on_slow=_slow56)
        if _md56 == "quit":
            ctx.log(f"BRAINQUIT: {ctx.quit_req} while waiting for the mod's data - stopping (modgen goes on in the background)")
            _autobrain_note(f"stopped for a new brain ({ctx.quit_req}) while waiting for the data of {LEVEL_INFO.get('mod')}"); _status("handed over to a new brain"); logthread.sync(ctx.logf); sys.exit(0)
        if _md56 == "busy": MOD_BUSY = (LEVEL_INFO.get("mod"), _t_md)
        if time.time() - _t_md > 3.0: _status(f"mod data {LEVEL_INFO.get('mod')} rebuilt in {time.time() - _t_md:.0f} s - loading the map", chat=f"AI brain: mod data rebuilt in {time.time() - _t_md:.0f} s, loading the map")
        else: _status(f"loading the map {LEVEL_INFO.get('key')}")
        _wp = _lvmod.data_path(HERE, "weapons")
        if os.path.basename(_wp) != os.path.basename(weapons.path): weapons.path = _wp; weapons.db = _dev_defaults(json.load(open(_wp))); weapons.log_modes(); ctx.log(f"WEAPONS data {os.path.basename(_wp)} ({len(weapons.db)} entries)")
        weapons.human_fire()   # v59z119: the HUMANFIRE line (how humans fire this mod's weapons, tools/replayfire.py) at the start, not at the first fight
        try:   # v59z124: static data audit of the running mod (tools/dataaudit.py) - DATAAUDIT line, E findings listed
            if os.path.join(HERE, "tools") not in sys.path: sys.path.insert(0, os.path.join(HERE, "tools"))
            import dataaudit as _da; _daf = [q for q in _da.run(HERE, weapons.data_mod()) if not q[1].startswith(os.path.join(HERE, "Maps")) or LEVEL_INFO.get("key") in q[1]]
            ctx.log(f"DATAAUDIT {weapons.data_mod()}: {sum(1 for q in _daf if q[0] == 'E')} E, {sum(1 for q in _daf if q[0] == 'W')} W (tools/dataaudit.py lists them)"
                    + "".join([f" | E {q[2]}: {q[3][:100]}" for q in _daf if q[0] == "E"][:8]))
        except Exception as e_: ctx.log(f"DATAAUDIT failed {e_!r}")
    except Exception as e_: ctx.log(f"MODGEN step failed {e_!r} - base game data")
# s8t339 (USER 2026-12-04 'Lets do 1,2,3,4,6,7'): housekeeping before any learned file is read (rules at brainlib/housekeep.py: logs capped, learned
# JSON checked / backed up / restored; switch housekeep) and this map's switch-trial overlay before the switches below are read (brainlib/swtrial.py;
# switch swtrial)
_LVL39 = os.path.join(HERE, "Maps", LEVEL_INFO["key"]) if LEVEL_INFO.get("key") else None
if _flag("housekeep", True):
    try:
        from brainlib import housekeep as _hk39; _hk39.run(HERE, _LVL39, log=ctx.log, root=False)   # the BF42AI learned files were guarded at the start
    except Exception as e_: ctx.log(f"HOUSEKEEP failed {e_!r}")
swtrial39 = None
if _LVL39 and os.path.isdir(_LVL39) and _flag("swtrial", True) and _flag("stuckaudit", True):
    try:
        from brainlib.swtrial import SwTrial as _SwT39; swtrial39 = _SwT39(_LVL39, _sw, log=ctx.log, here=HERE); swtrial39.overlay()
    except Exception as e_: swtrial39 = None; ctx.log(f"SWTRIAL failed {e_!r}")
# s8t336 (rule + facts at brainlib/reload.py): the map data this brain loads now; a build that finishes during the session hands over to a fresh brain at the
# next round start (auto-launch only). Switch 'slowreload'.
SLOW_RELOAD = _flag("slowreload", True); _MAP_SNAP = None; _RLD = {"n": 1, "why": None}
if SLOW_RELOAD and LEVEL_INFO:
    try:
        from brainlib import reload as _rld, mapauto as _ma36
        _MAP_SNAP = _rld.snapshot(HERE, LEVEL_INFO, _ma36.status)
        ctx.log(f"RELOAD map data at start: {_MAP_SNAP} - " + ("complete" if _MAP_SNAP and _MAP_SNAP["slow"] and not _MAP_SNAP["old_gen"] else "a build that finishes during this session hands over to a fresh brain at the next round start (auto-launch only)"))
    except Exception as e_: _MAP_SNAP = None; ctx.log(f"RELOAD snapshot failed {e_!r}")
GREN_ON, POSE_ON = _flag("grenades", True), _flag("poseaim", True)
ENGAGE_ONLY = _flag("engageonly", True)   # v59z127: targets only within the held weapon's reach (switch engageonly)
HUMSEAT_VEH_ON, HUMSEAT_VEH_M = _flag("hseatveh", True), 3.0   # s8t332: HUMANSEAT needs the player crewing a vehicle at that gun (switch hseatveh)
PAXFIRE_ON = _flag("paxfire", True)   # s8t332: the player's BAIL OUT / ABANDON reaches vehicle gun seats (seat_exit_tick); crew.py's passenger exits use the same switch
import brainlib.fight as _fmod; fight_mod = _fmod; _fmod.HUG_ON = _flag("hug", True); _fmod.CROUCH_PEEK = _flag("crouchpeek", True)
import brainlib.move as _mvmod; _mvmod.SIDESTEP = _flag("sidestep", True); _mvmod.LEARN = _flag("navlearn", True)   # v48x switches
_mvmod.JUMP_STUCK = _flag("jumpstuck", True)   # v50e: stuck at a low obstacle -> jump (jumpstuck.txt)
_mvmod.JUMP_SHIPEDGE = _flag("jumpshipedge", True)   # s8t348 (rule at move.JUMP_SHIPEDGE): no stuck jump over a ship's rail with no deck beyond
ADOPT = _flag("adopt", True)   # v53n (USER 2026-11-01: take over every crew): DLL v102l 'adopt 1' - adopt.txt '0' = native crews stay native
_mvmod.WP2D = _flag("wp2d", True)   # v49f switch wp2d.txt
HOLD_PATH = _flag("holdpath", True)   # v48z2 switch holdpath.txt: v48y A* walk to hold slots (A/B: hits fell t96l 431/267 -> t96m 236/184, t96n 223/245)
_fmod.HUNT_ON = _flag("hunt", True)   # v48w switch hunt.txt (USER 2026-10-31: hunt a target no nearby spot sees)
if not _flag("spotfar", True): _fmod.SPOT_RINGS = (0.0, 2.5, 5.0, 8.0)   # v48w switch spotfar.txt: '0' = old rings (no 12 / 16 m)
HUNT_MAX_S, HUNT_NEAR_M, HUNT_REPATH_M, HUNT_WP_M = 15.0, 5.0, 6.0, 2.0   # [D] v48w: give up / close enough / target moved -> new path / waypoint reached
DEF_WIN = _flag("defwin", True)   # v49h switch defwin.txt (needs spots.txt '1')
DEF_HIT_S, DEF_COOL_S, DEF_R, WINHOLD_DEF_S = 2.0, 20.0, 25.0, 30.0   # [D] v49h: hit this recently / once per / window within (3D) / defend watch time
def_cool = {}
# v49o (USER 2026-10-31: 'unless a bot is making sure the building is empty, if it is running up the stairs of a building, it should be doing that for
# a purpose i.e. taking position in one of the windows' + take a window early when enemies are heard / reported, before contact): EARLY WINDOW
EARLY_WIN = _flag("earlywin", True)   # switch earlywin.txt (needs spots.txt '1')
EW_MIN_M, EW_MAX_M, EW_MEM_S, EW_R, EW_COOL_S, EW_CHK_S, EW_TEAM_MAX = 20.0, 70.0, 4.0, 35.0, 30.0, 1.0, 8   # [D] known enemy at / younger than /
ew_cool, ew_chk = {}, {}   # window within (3D) / once per (also counted from any window end) / check rate / early-window bots per team at once
bld_recent = {}   # v49m: (botIdx, link) -> recent entry times
# s8t490 LINKOUT (soak round 12-21 03:03 FH Foy [V]: bot58 24 x through the same building passage in 14 s, bots 30 and 16 the same, three men circling 1 m from their goal): the passage ends at its door node, a cell the street
# map calls wall; from a wall cell the route starts at the man's LAST OPEN cell (v43c) - still the one in front of the entrance - and leads through the passage again; each 'done' then counted as 'somebody got through', so
# the loop guard kept the link. NOW: through = his last open cell is the one on the far side
LINKOUT_ON = _flag("linkout", True)
BLD_DOOR_M, BLD_DOOR_S, BLD_LOOP_S, BLD_LOOP_N = 0.8, 6.0, 30.0, 3
BLD_FIGHT_M = 15.0   # [D] v49n: a building walk breaks off for a fight only for an enemy SEEN this close   # [D] v49m: doorway reached within / give the approach up after / loop window / entries
bld_active = {}   # v49l: botIdx -> (link, start time, the plan dict walking it, x, z at the start)
# v59z220 THE CLIMB IS KEPT (USER 2026-12-01 Omaha test 02:30: 'Allied bots still seem a little slow getting up the bunkers'). FACTS [V bf42brain.log +
# replay_20261201-022948, session scratchpad climb_funnel.py]: the east door opened 02:36:24, the first man stood on the bluff above it 02:41:49; doorway
# -> top floor 25 s in the median (11 s the round before), then 32 s (90 %: 176 s) ON the top floor. WHY: (1) of 40 building walks 17 'ended by plan
# none' - every one in the second the commander / fire-and-movement re-tasked the squad (release drops the plan on the stairs: the man walks back OUT
# and in again, 'PRE EXIT'); (2) 02:40:06 'link 15 disabled: bot20 entered it 3x in 30 s' - the east stairs shut for the whole team to the round's end
# by one man whom a make-way, a burst and a re-task had interrupted: the men turned round to the west bunker / the gate; (3) 122 x 'squad position: no
# walking route (A* 40000)' (a search of the flat map for a spot up on the bluff), 42 of 82 logged 'holds where it stands' - crouched in the hall / on
# the top floor; (4) men on the top floor over link 19's ground-floor end 'entered' it (3 x at y 40.7) = walked back down; (5) 8 walks broken off by
# 'fires toward us' inside the walls. RULES [D]:
#  - a man on a building walk keeps it when his squad is re-tasked; he picks the new task at its end (bld_redo)
#  - a squad position (fire team / a point not his team's) that lies beyond a building passage on his way, or any while he stands on a building's upper
#    floor, is not taken: he walks on to the objective (_dp_beyond); an attacker never holds where he stands because his slot has no walking route
#  - a link goes bad for the round only when LINK_BAD_BOTS different men failed on it within LINK_BAD_S and nobody got through in LINK_OK_S (links never
#    used before and away from doors: one man, as before); entries cut short by a fight / make-way / re-task are no loop; a door link / one that carried
#    somebody before is back in use after LINK_RETRY_S
#  - a link is entered only from its own floor (LINK_FLOOR_M); on a building walk 'fires toward us' / 'hit a team-mate' is no reason to stop (a hit is)
#  - a man within LR_KEEP_WALK_M of the passage he is walking to keeps it (as at a gate, v59z218)
LINK_BAD_BOTS, LINK_BAD_S, LINK_OK_S, LINK_RETRY_S, LINK_LOOP_M, LINK_FLOOR_M = 3, 120.0, 150.0, 90.0, 3.0, 3.0
LR_KEEP_WALK_M = 45.0
CLIMB_KEEP = _flag("climbkeep", True)   # switch climbkeep '0' = off
link_rec = {}   # link -> {"ok": last time somebody got through, "bad": [(t, bot)], "off": t it went bad this round}
dpb_cache = {}  # bot -> (t, x, z, slot x, slot z, answer) of _dp_beyond
def link_failed(li, i, why, now):
    """v59z220: a man failed on through-building link li (fail / timeout / loop) -> True when the link is now bad for the round"""
    if getattr(ctx, "frozen", False): ctx.inc("freeze_link_skip"); return False   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted
    r = link_rec.setdefault(li, {"ok": -1e9, "bad": [], "off": None})
    r["bad"] = [q for q in r["bad"] if now - q[0] < LINK_BAD_S and q[1] != i] + [(now, i)]
    known = li in (getattr(NAV, "keep_links", None) or ()) or r["ok"] > 0
    if CLIMB_KEEP and known and (len(r["bad"]) < LINK_BAD_BOTS or now - r["ok"] < LINK_OK_S):
        ctx.inc("link_kept")
        if ctx.rn("link_kept") <= 40: ctx.log(f"BLD link {li} kept: bot{i} {why} ({len(r['bad'])} of {LINK_BAD_BOTS} men in {LINK_BAD_S:.0f} s" + (f", somebody got through {now - r['ok']:.0f} s ago" if r["ok"] > 0 else "") + ")")
        return False
    NAV.link_bad.add(li); r["off"] = now; return True
# s8t441 SWIMLINK (USER 2026-12-13: false ways out of the water 'are learned from so the same mistakes aren't made again'). FACT [V Essen 21:45-21:47]: bots 38 and 62
# swam against a bridge pillar for a building link that starts on its top; only men on foot taught the brain anything about a link. RULE [D]: a swimmer who made no
# headway for 2 x SWIM_STALL_S within SWIMLINK_M of the water end of the link his route takes counts against it; SWIMLINK_N such stalls and nobody through it this
# round -> out of use at once, on this map from the next round's start on too (navauto.save_bld 'link_sure'), and carried over when the map is built again
SWIMLINK_ON, SWIMLINK_M, SWIMLINK_N = _flag("swimlink", True), 6.0, 2   # switch swimlink
ostep_t = {}   # s8t441: bot -> last OBJSTEP line
swim_lk = {}   # link -> number of stalls at its water end this round
def swim_link(i, b, pl, now):
    if not SWIMLINK_ON or NAV is None or getattr(ctx, "frozen", False): return
    cp_ = pl.get("cp"); wat_ = getattr(NAV, "water", None)
    if wat_ is None or cp_ not in NAV.field: return
    try:
        w0_ = NAV.wlink; NAV.waypoint(cp_, b["x"], b["z"]); wl_ = NAV.wlink; NAV.wlink = w0_
        if wl_ is None or not wat_[wl_[1]]: return
        li = wl_[0]; x_, z_ = NAV.x0 + wl_[1] % NAV.w + 0.5, NAV.z0 + wl_[1] // NAV.w + 0.5
        if math.hypot(x_ - b["x"], z_ - b["z"]) > SWIMLINK_M or li in (getattr(NAV, "keep_links", None) or ()): return
        r = link_rec.setdefault(li, {"ok": -1e9, "bad": [], "off": None})
        if r["ok"] > 0: return
        n_ = swim_lk[li] = swim_lk.get(li, 0) + 1; ctx.inc("swim_link_stall")
        if n_ >= SWIMLINK_N and li not in NAV.link_bad:
            NAV.link_bad.add(li); r["off"] = now; NAV.__dict__.setdefault("link_sure", set()).add(li); ctx.inc("swim_link_off")
            ctx.log(f"SWIMLINK building link {li} at ({x_:.0f},{z_:.0f}) cannot be reached from the water ({n_} swimmers stood still at it, bot{i} last) - out of use, learned for this map")
    except Exception as e_:
        ctx.inc("swim_link_exc")
        if ctx.stats["swim_link_exc"] <= 3: ctx.log(f"SWIMLINK failed {e_!r}")
def link_tick(now):
    """v59z220: links that went bad this round and are known to work come back after LINK_RETRY_S"""
    for li, r in link_rec.items():
        if r["off"] is not None and now - r["off"] > LINK_RETRY_S and li in NAV.link_bad and (r["ok"] > 0 or li in (getattr(NAV, "keep_links", None) or ())):
            r["off"] = None; r["bad"] = []; NAV.restore_links([li]); ctx.inc("link_back"); ctx.log(f"BLD link {li} back in use after {LINK_RETRY_S:.0f} s")
react = {}; REACT_GAP_S, REACT_DEG = 2.0, 10.0   # v49h reaction metric [D] (v49i: 5 -> 10 deg)
WINHOLD_S = 10.0   # [D] v49f (was 25, USER OK 2026-10-31 after the window A/B): watch this long after the last sighting (each sighting restarts it)
OBJ_STUCK_ARRIVE_M = 20.0   # [D] v59z65: an OBJ walker stuck twice this close to the point centre counts as arrived (holds there)
AMB_ABORT_M = 30.0   # [D] v59z63: a mine ambush is broken off only by an enemy (not the ambushed vehicle's crew) seen within this
WIN_MAX_S, WIN_ABORT_M = 25.0, 15.0   # [D] v49b: give up the window walk / an enemy seen this close -> fight where it stands
WINBAN_ON, WINBAN_M = _flag("winban", True), 6.0   # s8t424 WINBAN (rules in win_step): a window walk that timed out this far short bans its spot
BLD_ROUTES = _flag("bldroutes", True)   # v49a switch bldroutes.txt: walk through-building links (off = descents stop at link cells -> the 2D field only)
QUAR_S = 10.0   # [D] v49d: a bot whose tick step raised is skipped this long
BW_DOOR_M = 1.2   # [D] v49r: bwalk switches to the building walker within this of the chosen street door
BW_WALL_S, BW_WALL_N = 3.0, 1   # [D] v59z223 (bwalk, a man outside a wall)
BW_NEAR_M = 4.0   # [D] v49c: bwalk approaches the goal piece's nearest node within this when the building walker has no start node
BLD_START_M, BLD_T0_S, BLD_S_PER_M = 2.5, 8.0, 1.0   # [D] v49a: start the building walk within this of the link cell / time limit = T0 + s per link metre
FLANK_DECIDE = _flag("flankdecide", True)   # v48z11 switch flankdecide.txt
FD_HOLD_S, FD_HEARD, FD_HIT, FD_BASE, FD_ANG, FD_REM, FD_NOISE = 2.0, 0.4, 1.4, 0.35, 0.35, 0.5, 0.15   # [D] v48z11 flank_decide weights
FD_SWITCH = 0.10   # [D] v59z121: margin the other choice needs to replace the one a flanking bot has made
LANE_RETRY_S, LANE_RETRY_MAX_S = 0.1, 30.0   # v58l (s7t34: lane_field_pending 754 - bots stuck on the road lane after 8 s of pending fields): 8 -> 30
PREWARM_S = 4.0   # [D] v49k (USER OK 2026-10-31: 'option 1'): start-up time for the flank start fields   # [D] v48z8: re-choose a lane while flank fields are pending / give up after
HUNT_MEM_S = 3.0   # [D] v48z7: team memory of the hunted target younger than this moves the hunt goal to its live position
from brainlib.audit import Audit; audit = Audit(ctx, items, weapons, health, hits); audit.fighter = fighter; audit.perc = perc   # v38 runtime auditor
from brainlib.pose import Poses; poses = Poses(ctx, items, human); perc.poses = poses   # v37d target pose
INF_FOG_FRAC = 0.5   # [D] v58y: soldiers see / engage up to the middle of the fog band
MAPVIEW_ON = _flag("mapview", True)   # v50c (USER 2026-11-01: 'view distance should come from each individual map'): Maps/<level>/map.json
if MAPVIEW_ON:                          # view_distance (Init.con Game.setViewDistance, tools/mapinfo.py) -> own-eyes range + weapon range cap
    try:
        import json as _json, brainlib.perception as _percmod, brainlib.nav3d as _n3m
        _mjp = os.path.join(HERE, "Maps", _n3m.PRE or "Stalingrad", "map.json"); _mj = _json.load(open(_mjp))
        _vd = float(_mj["view_distance"])
        # v58y (USER 2026-11-02 s7t46: killed by a Sten he could not see in the fog). FACTS: Cassino Init.con renderer.fogstart 45 / fogend 250,
        # Game.setViewDistance 250; tools/mapinfo.py read only 'fogLinearStart / End' -> map.json had no fog; s7t46 Allied bots (Sten bot45, BAR
        # bot12, bot27, bot30) fired at the user from 202-203 m. [D] soldier-vs-soldier sight (perception VIS_M) and infantry weapon range
        # (weapons.view) = fog start + INF_FOG_FRAC x (fog end - fog start), capped by the view distance; vehicle sight keeps the view distance.
        _fog = _mj.get("fog")
        if not (isinstance(_fog, list) and len(_fog) == 2 and None not in _fog) and LEVEL_INFO and LEVEL_INFO.get("archives"):
            try:
                sys.path.insert(0, os.path.join(HERE, "tools")); import gamefs as _gfs
                _ents = {}
                for _a in LEVEL_INFO["archives"]: _ents.update(_gfs.read_some(_a, lambda n: n.endswith("/init.con") and "/menu/" not in n))
                _fs = _fe = None
                for _bb in _ents.values():
                    for _ln in _bb.decode("latin1").splitlines():
                        _p = _ln.split()
                        if len(_p) >= 2 and _p[0].lower() in ("renderer.fogstart", "renderer.foglinearstart"): _fs = float(_p[1])
                        if len(_p) >= 2 and _p[0].lower() in ("renderer.fogend", "renderer.foglinearend"): _fe = float(_p[1])
                if _fs is not None and _fe is not None:
                    _fog = [_fs, _fe]; _mj["fog"] = _fog; _json.dump(_mj, open(_mjp, "w"))
            except Exception as _e2: ctx.log(f"MAPVIEW fog not read from the level archives ({_e2!r})")
        _vi = _vd
        if isinstance(_fog, list) and len(_fog) == 2 and None not in _fog and _fog[1] > _fog[0]: _vi = min(_vd, _fog[0] + INF_FOG_FRAC * (_fog[1] - _fog[0]))
        # s8t513 FOGNEG (BattleGroup42 player): a fog band that starts far behind the camera (Commandos -50..50, Snowy Park -100..50) has its middle at 0 m or below: soldiers were blind
        # past 20 m and every 'x or view distance' test read the 0 as no limit, so gun crews fired 380 m through solid fog. There the limit is 70 % of the fog end.
        if _flag("fogneg", True) and isinstance(_fog, list) and len(_fog) == 2 and None not in _fog and _fog[1] > max(_fog[0], 0.0) and _vi < 0.2 * _fog[1]: _vi = min(_vd, 0.7 * _fog[1])
        if isinstance(_fog, list) and len(_fog) == 2 and None not in _fog and _fog[1] > max(_fog[0], 0.0): _percmod.FOG_END_M = _fog[1]   # s8t513 FOGVEH
        _percmod.VIS_M = _vi; _percmod.VIS_VEH_M = _vd; weapons.view = _vi; _percmod.VIEW_M = _vd   # s8t364 FOGCAP: perception.view_cap
        if isinstance(_fog, list) and len(_fog) == 2 and None not in _fog and _fog[1] > _fog[0]:   # s8t447 FOGGUN: crews see men this far
            _percmod.CREW_SOLDIER_M = _percmod.CREW_REPORT_M = min(_vd, max(_vi, _fog[0] + _percmod.GUN_FOG_FRAC * (_fog[1] - _fog[0])))
            if _percmod.FOGCREW_ON: _percmod.CREW_SOLDIER_M = _percmod.VEH_FOG_M = _vi   # s8t486 FOGCREW: crews take men and land vehicles as far as a soldier sees
        ctx.log(f"MAPVIEW view distance {_vd:.0f} m, fog {_fog} -> soldier sight / infantry weapon range {_vi:.0f} m, vehicle sight {_vd:.0f} m, crews' targets on the ground to {_percmod.VEH_FOG_M or _vd:.0f} m")
    except (OSError, ValueError, KeyError) as _e: ctx.log(f"MAPVIEW off - no view_distance ({_e!r})")
GUNNER_ON = _flag("gunner", True)   # v50a: brain gunners in stationary guns (brainlib/gunner.py); gunner.txt '0' = off
from brainlib.grenade import Grenades; import brainlib.fight as _fm; gren = Grenades(ctx, items, hits, human, _fm)   # v37
import brainlib.grenade as _grm; _grm.QUICK = _flag("grenquick", True); _grm.MOBILE = _flag("grenmobile", True)   # v59z71: full-power quick throws / throwing on the move
import brainlib.dodge as _dgm; DODGE_ON = _flag("grendodge", True)   # v59z77 (USER 2026-11-12): bots run away from a grenade that lands near them
dodge = _dgm.Dodge(ctx, rounds, mover, clear=lambda x0, z0, x1, z1: NAV is None or NAV._clear(x0, z0, x1, z1)); dodge.on = DODGE_ON
cover_jobs = CoverJobs(ctx)   # v48t
def _ttk_of(e, d):                                   # v36u2: enemy e's held weapon -> modelled seconds to kill at distance d (None = unknown)
    if e == "H": return None
    from brainlib.weapons import ttk as _ttk
    w = weapons.stats(e)
    if not w or w.get("damage") is None or w.get("rpm") is None or w.get("spread_deg") is None or w.get("dev_mod") is None: return None
    return _ttk(max(d, 1.0), w)
perc.ttk_of = _ttk_of               # v36 (DLL v76): the human player is seen / heard / targeted like a bot
heal_check = {}                                      # botIdx -> last time medic.wants() ran
last_pos, vanish, last_burst = {}, [], [0.0]        # v36m
plan_who, RESPAWN_JUMP_M = {}, 60.0   # v59z178: bot -> (soldier object, x, z) when last in the infantry list; a plan is dropped when it comes back as another soldier [D]
human_log = {}
idle_log = {}
last_tb = {}                                         # v36y: botIdx -> last chosen target key                                        # v36q                                       # v36d: botIdx -> last HUMANNEAR log time
ctx.on("planrep", lambda d: ctx.log(d.strip())); ctx.on("nplan", lambda d: ctx.log(d.strip()))
ctx.on("ctlx", lambda d: None if d.startswith("ctlx ok") else ctx.log(d.strip()))
try: OWN = int(_sw.raw("own").strip())   # v40v (DLL v83): 0 off, 1/2 brain owns every AI infantry bot (no native actions)
except (OSError, ValueError): OWN = 0
try: NPLAN = int(_sw.raw("nplan").strip())
except (OSError, ValueError): NPLAN = 1

STAND_UP_S = 0.5   # time for the zero Crouch/Lie writes to land before the bot is handed back (ctl ms=0 also clears ctlx overrides)

def release(i, now=None):
    """End the brain's ctl on the bot. v59m (DLL v103x, USER: no game-AI handoffs): the bot then gets ZERO input, not the native AI - the OWN
    objective logic gives an idle bot its next plan. A posed bot is first held (ctl 600 ms) with Crouch/Lie/Reload overrides = 0."""
    ctx.send(f"aim {i} 0 0 0 0"); ctx.send(f"mv {i} 0 0 0 0")   # v30; v32
    if i in ctx.posed:
        ctx.send(f"ctl {i} 0 0 600"); fighter.stand(i); ctx.pending[i] = (now or time.time()) + STAND_UP_S
    else: ctx.send(f"ctl {i} 0 0 0")

def is_defending(i, pl):
    """v58x (USER 2026-11-02: SMG bots attacking keep closing in even while engaging; defending, they should not run into the open): holding a point
    (OBJHOLD / WINHOLD) or the bot's objective is already its team's (live CP owner) -> defending; else (enemy / neutral objective) attacking"""
    if pl and pl.get("state") in ("OBJHOLD", "WINHOLD"): return True
    cp_ = (pl or {}).get("cp") or ctx.__dict__.get("last_obj", {}).get(i)
    t_ = hits.team.get(i)
    return bool(cp_ and t_ and cps.owned_by(cp_) == t_)

ADV_RECHECK_S = 2.0   # [D] v58x: an attacking SMG bot in a FIGHT beyond its falloff start re-checks the advance this often
ADV_KEEP = _flag("advkeep", True); ADV_KEEP_PAD_M = 10.0   # s8t333 (rule at the 'respawned?' guard in the bot loop) [D]
adv_chk = {}

def want_advance(i, b, pl, now):
    """v36o: True if bot i's weapon wants to be closer (distance > its close_in_m + ADVANCE_SLACK_M) -> MOVE to a hidden spot nearer the
    threat (cover.plan_cover advance=True), continuous, instead of standing to fight. Logged + counted."""
    c = weapons.advance_m(i)   # v59z109: + the human kill distance of the weapon (replays)
    if c is None or b.get("t") is None: return False
    hm_ = weapons.close_in_m(i) is None   # v59z110: the human-distance rule (FACT [V round on v59z109]: 4 advances, none with a Bar1918 / Type99 - why is not in the log)
    d = math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2]))
    if hm_: ctx.inc("advh_call")
    if d <= c + ADVANCE_SLACK_M:
        if hm_: ctx.inc("advh_near")
        return False
    if hm_ and is_defending(i, pl): ctx.inc("advh_defend")
    if is_defending(i, pl): ctx.inc("advance_skip_defend"); return False   # v58x (USER 2026-11-02): a defender with an SMG fights from its position, no run into the open
    r = cover_jobs.get(i, b, True, now)   # v48t: background job; PENDING = keep the current plan this tick (callers 'continue')
    if r is COVER_PENDING:
        if hm_: ctx.inc("advh_pending")
        return True
    if r is None or r[2] is None:
        ctx.inc("advance_nospot")
        if hm_: ctx.inc("advh_nospot")
        return False
    if hm_: ctx.inc("advh_move")
    best = r[2]; ctx.plan[i] = dict(state="MOVE", target=(best[1], best[2]), t0=now, why=f"advance: {d:.0f} m > {c:.0f} m ({weapons.template_of(i)}); cover {best[0]:.0f} m", adv=True, cpose=best[3] if len(best) > 3 else None, ad0=best[0])   # s8t333: ad0 = the spot's distance (advkeep)
    ctx.inc("advance"); ctx.inc("advlog")
    if ctx.rn("advlog") <= 40: ctx.log(f"bot{i} ADVANCE {ctx.plan[i]['why']}")
    return True

def flush_pending(now):
    for i, t in list(ctx.pending.items()):
        if now >= t:
            ctx.pending.pop(i)
            if i not in ctx.plan: ctx.send(f"ctl {i} 0 0 0")   # a new plan took the bot meanwhile: it keeps control

# v41 objectives + navigation (user 15:59: brain does ALL AI travel). Control points / walking-distance fields: brainlib/nav.py.
from brainlib import nav as navmod
from brainlib.core import CTL_MS
try: LEVEL = (_sw.raw("n3dpre").split() or ["Stalingrad"])[0]   # v53: the level = n3dpre.txt (as the building map, vehicles, guns)
except OSError: LEVEL = "Stalingrad"
if LEVEL == "0": LEVEL = "Stalingrad"
if LEVEL_INFO: LEVEL = LEVEL_INFO["key"]   # v55: detected (n3dpre.txt only when detection failed)
NAV = navmod.load(HERE, level=LEVEL, links=_flag("bldroutes", True))   # v53: Maps/<LEVEL>/nav_<level>.bin (was always Stalingrad); v49a: bldroutes.txt '0' loads nav_<level>_nolinks.bin (fields without building links)
if NAV is not None and LEVEL_INFO:   # s8t347 (rule ROUND POINTS at brainlib/level.py, switch cpmodes): only the points the game reports this round
    try:
        from brainlib import level as _lv47
        _cm47 = NAV.meta.get("cp_modes"); _dr47 = NAV.keep_cps(_lv47.active_cps({k_: v_[:2] for k_, v_ in NAV.cps.items()}, _cm47))
        ctx.log(f"CPMODE {LEVEL_INFO.get('mode')}: points of this round {sorted(NAV.cps)}" + (f", dropped (other modes' points) {sorted(_dr47)}" if _dr47 else "")
                + ("" if _cm47 else " - map data built before s8t347 (co-op points only; MAPGEN 27 rebuilds it)"))
    except Exception as e_: ctx.log(f"CPMODE point filter failed {e_!r} - every point of the map data kept")
if NAV is not None and hasattr(NAV, "real_costs"):   # s8t506 BRIDGECOST (rules in nav.py): before every table and field
    _rc506 = NAV.real_costs()
    if _rc506 or NAV.swim_old: ctx.log(f"BRIDGECOST a swimming step costs {NAV.swim}; {_rc506} of {len(NAV.bridge_li)} bridges that are links at their own length; for the flank lanes: " + (", ".join(f"({NAV.x0 + q_[1] % NAV.w},{NAV.z0 + q_[1] // NAV.w})-({NAV.x0 + q_[2] % NAV.w},{NAV.z0 + q_[2] // NAV.w}) {q_[3] / 10:.0f} m" for q_ in NAV.bridges()) or "none"))
if NAV is not None: NAV._build_pen()   # v48w: wall-penalty table once at start (0.35 s) - hunt A* and point fields need it
ctx.nav = NAV   # v41s: move.py STUCKPOS reads the grid
try:   # s8t441 WAYOUT (switch wayout): the ways out of closed ground made by the map build
    from brainlib import wayout as _womod
    WAYOUT = _womod.load(os.path.dirname(NAV.path), ctx.log) if NAV is not None else None
    if NAV is not None: NAV.wayout = WAYOUT
    if WAYOUT is not None: WAYOUT.nav = NAV   # s8t510 WAYOPEN
except Exception as _e: WAYOUT = None; ctx.log(f"WAYOUT not used: {_e!r}")
ctx.wayout = WAYOUT
if NAV is not None:   # v59z67: learned jump links (replay players' obstacle jumps, tools/replaylearn.py)
    try:
        _nj = mover.load_jumps(os.path.join(os.path.dirname(NAV.path), "human_jumps.json"))
        if _nj: ctx.log(f"JUMPSPOT {_nj} learned jump links (human_jumps.json)")
    except Exception as e: ctx.log(f"JUMPSPOT load failed {e!r}")
    if _flag("jumpfall", True):   # s8t336 (rule at move.JUMP_FALL): links off a deck / into its rim are falls - not used
        try:
            try: _rim36 = {tuple(int(v_) for v_ in k_.split(",")) for k_ in (json.load(open(os.path.join(os.path.dirname(NAV.path), "deck_rim.json"))).get("cells") or {})}
            except (OSError, ValueError): _rim36 = set()
            _pg36 = mover.purge_deck_links(os.path.join(os.path.dirname(NAV.path), "human_jumps.json"), NAV, _rim36)   # before navauto reads the jump cells
            if _pg36 and _pg36[0]: ctx.log(f"JUMPSPOT deck purge: {_pg36[0]} links off a bridge deck / at its rim and {_pg36[1]} cells under them taken out of human_jumps.json (copy: human_jumps.json.s336bak)")
            _nd36 = mover.drop_deck_links(NAV, _rim36)
            if _nd36: ctx.log(f"JUMPSPOT {_nd36} learned links dropped: they leave a bridge deck or touch its rim (falls, not obstacle jumps)")
        except Exception as e: ctx.log(f"JUMPSPOT deck filter failed {e!r}")
    if _flag("pitjump", True):   # s8t336 (rule at move.PIT_JUMP): the cells under small static objects (sandbag rings filled solid, carts ...)
        try:
            try:   # review s8t336: built / brought up to date first (navauto's ensure runs later in the start; a new map or OBST_VER would leave none / stale cells)
                from brainlib.hazards import ensure_obstacles as _eo36
                _eo36(HERE, os.path.basename(os.path.dirname(NAV.path)), ctx.log)
            except Exception as e: ctx.log(f"PITJUMP obstacles build failed {e!r}")
            mover.obst = {tuple(int(v_) for v_ in k_.split(",")) for k_ in (json.load(open(os.path.join(os.path.dirname(NAV.path), "obstacles.json"))).get("cells") or {})}
            ctx.log(f"PITJUMP {len(mover.obst)} small-object cells (obstacles.json)")
        except (OSError, ValueError, AttributeError) as e: ctx.log(f"PITJUMP no obstacles.json cells ({e!r})")
    NAV.grid0 = bytes(NAV.grid)   # v59z69: the walking map as loaded, before this start's learned cells (strip survey, live jump links)
survey = None   # v59z69 (USER 2026-11-11: what the replays taught is found on every map): thin blocked strips probed with game rays, brainlib/survey.py
if NAV is not None and _flag("stripsurvey", True):
    try:
        from brainlib import survey as _svmod
        _nsl = mover.add_links(_svmod.load_links(os.path.dirname(NAV.path)))
        survey = _svmod.Survey(ctx, NAV, os.path.dirname(NAV.path))
        ctx.log(f"SURVEY on: {len(survey.res)} strips known from earlier rounds, {_nsl} jump links over low obstacles (strip_survey.json)")
    except Exception as e: survey = None; ctx.log(f"SURVEY start failed {e!r}")
if NAV is not None and mover is not None:   # s8t341 (rules at tools/geowalls.py CLIFF_DY): the map build's jump links up low steps (trench sides a man jumps out of)
    try:
        from brainlib import navrules as _nr41
        _ngl41 = mover.add_links(_nr41.geo_links(os.path.dirname(NAV.path)))
        ctx.log(f"GEOJUMP {_ngl41} jump links up low steps (geo_walls.json ver 3, map build)" if _ngl41 else "GEOJUMP no jump links (geo_walls.json older than ver 3, none on this map, or switch geojump 0)")
    except Exception as e: ctx.log(f"GEOJUMP load failed {e!r}")
TRAPS = None   # s8t337 (rules at brainlib/trapuse.py, navrules TRAP_ON): the map build's trap audit (tools/trapaudit.py -> traps.json)
if NAV is not None and _flag("trapuse", True):
    try:
        from brainlib import trapuse as _tu37
        TRAPS = _tu37.load(os.path.dirname(NAV.path), log=ctx.log)
        if TRAPS is None: ctx.log("TRAPS no traps.json of this generator yet (the map build's trap audit writes it) - as before")
        else: _ntl37 = mover.add_links(_tu37.links(TRAPS)); ctx.log(f"TRAPS {_tu37.summary(TRAPS)} | {_ntl37} jump links added to the Mover")
    except Exception as e: TRAPS = None; ctx.log(f"TRAPS load failed {e!r}")
if NAV is not None and _flag("navlearn_auto", True):   # v54d (USER: every learned behaviour applies at the next round by itself): learned infantry cells
    try:
        from brainlib.navauto import apply_and_bake as _nav_learn_apply
        _nl = _nav_learn_apply(NAV, HERE, log=ctx.log); ctx.stats["navlearn_start"] = _nl[0]
        from brainlib.navauto import water as _nav_water; _ws_ = _nav_water(NAV, HERE, LEVEL_INFO, log=ctx.log)   # v57: deep water (swimming)
        # v59y (USER: the side-slope change on Tobruk, Stalingrad, Midway and every future map): a map with neither layer gets both jobs at this start
        from brainlib.navauto import slope as _nav_slope; _nav_slope(NAV, HERE, LEVEL_INFO, log=ctx.log, water_started=bool(_ws_))   # v58o: 30-36 deg ground (tools/navslope.py)
        try:   # v58p: the opened 30-36 deg cells (meta['slope']) -> SLOPEUSE diagnostics in report()
            import zlib as _zl, base64 as _b64
            _sm = _zl.decompress(_b64.b64decode(NAV.meta["slope"])) if NAV.meta.get("slope") else None
            SLOPE_MASK = _sm if _sm is not None and len(_sm) == NAV.w * NAV.h else None
        except Exception: SLOPE_MASK = None
        from brainlib import climbout as _co510; mover.add_links(_co510.links(NAV))   # s8t510 CLIMBOUT
    except Exception as e_: ctx.log(f"NAVLEARN start failed {e_!r}")
from brainlib import legsight   # s8t493: men beside a bridge's end
from brainlib import bankout   # s8t498: men at the foot of a bank
from brainlib import wayin as _wi509, otherway as _ow509   # s8t509 WAYIN / FRESHDECK, OTHERWAY
from brainlib import switches as _sw498; PLANKEEP_ON = _sw498.flag("plankeep", True)   # s8t498 (rule at heard_far_skip)
from brainlib import vehalert as _va   # s8t494: soldiers and enemy armour
from brainlib.cps import CPs
cps = CPs(ctx, NAV)   # v43a
from brainlib.tickets import Tickets
tickets = Tickets(ctx) if _flag("tickets", True) else None   # v59z53 (USER s8t98): live tickets from engine memory, every map and mod (brainlib/tickets.py)
from brainlib.hold import Holds
import brainlib.hold as _holdmod   # v59z96: OUT_ARRIVE_M
holds = Holds(ctx, NAV, cps, perc, hits)   # v44a hold slots
ctx.holds = holds   # v59z96: scorecard (men inside the radius of calm / contested own points)
LVL_DIR = os.path.dirname(NAV.path) if NAV is not None and getattr(NAV, "path", None) else None   # v59z69: Maps/<level> (replay_learned.json sections)
if LVL_DIR:
    _nh = holds.load_human(LVL_DIR)
    if _nh: ctx.log(f"HOLDLEARN {_nh} human hold positions at {len(holds.hpos)} point / team pairs (replay_learned.json)")
from brainlib.lanes import Lanes, VIA_REACH_M; lanes = Lanes(ctx, NAV, hits)   # v45a approach lanes
lanes.cps = cps   # v59z96: who owns a point (the expected enemy eye of an approach)
import brainlib.lanes as lanes_mod; lanes_mod.WIDE = _flag("flankwide", True)   # v48z9 switch flankwide.txt
# v59z121 COVER BY WEAPON LETHALITY (USER 2026-11-17: 'build this please. Make the cover aspect scale with weapon damage (i.e. mods with higher damage
# weapons prefer cover more than other mods/the base game)'; earlier: in the base game weapons are weaker and accurate on the move - moving / zig-zag
# fits; in FH one or two shots kill - positioning / flanking / cover matter more). L = weapons.lethality() (FH 2.2, base game / XPack1 1.0 [V files])
# scales, once per brain start (one mod per process) [D]: the under-fire ray cover search rings (cover.RINGS 6 / 12 m -> out to 12 x L, 6 m steps)
# and its terrain candidates (T_RINGS out to 20 x L, max 32 m), the heightmap cover search (fight.TCOVER_R_M 12 -> 12 x L), the risk a bot takes
# to push a flag across open ground instead of seeking cover (fight.PUSH_RISK 2 -> round(2 / L)) and the cost of exposed metres on the final
# approach when a lane is chosen (lanes.COVER_W 1.5 -> 1.5 x L). Base game: all unchanged (L = 1.0). Switch 'lethalcover' (default 1).
LETHAL_L = 1.0
if _flag("lethalcover", True):
    try:
        LETHAL_L = weapons.lethality()
        if LETHAL_L > 1.0:
            import brainlib.fight as _fm_l
            _r_out = 12.0 * LETHAL_L; cover_mod.RINGS = tuple(float(r) for r in range(6, int(_r_out) + 1, 6))
            cover_mod.T_RINGS = tuple(sorted(set(list(cover_mod.T_RINGS) + [float(r) for r in range(24, int(min(32.0, 20.0 * LETHAL_L)) + 1, 4)])))
            _fm_l.TCOVER_R_M = 12.0 * LETHAL_L; _fm_l.PUSH_RISK = int(round(2.0 / LETHAL_L)); lanes_mod.COVER_W = 1.5 * LETHAL_L
            ctx.log(f"LETHAL cover scaled x{LETHAL_L:.2f}: ray rings {cover_mod.RINGS}, terrain rings {cover_mod.T_RINGS}, heightmap search {_fm_l.TCOVER_R_M:.0f} m, push risk {_fm_l.PUSH_RISK}, lane exposure weight {lanes_mod.COVER_W:.2f}")
    except Exception as e_: ctx.log(f"LETHAL scaling failed {e_!r}")
# s8t333 (USER FH Foy 03:06: bots 'did not seem to react to my threat ... account for threats at distance'). FACT [code]: perception.danger counted an
# enemy BOT firing toward / targeting a bot only within DANGER_M 80 m (the human within DANGER_HUMAN_M 300 m), and the weapon test (its model ttk at
# that distance <= DANGER_TTK_S) already rates the weapon. In a lethal mod (L >= weapons.LETHAL_LONG_MIN; FH 2.20) a bot's shot counts out to the
# soldiers' sight range (perception.VIS_M, the map view / fog rule), capped at DANGER_HUMAN_M [D]; base game unchanged. Switch 'lethaldanger'.
if _flag("lethaldanger", True):
    try:
        import brainlib.perception as _perc_l, brainlib.weapons as _wm_l
        if LETHAL_L >= _wm_l.LETHAL_LONG_MIN or (not _flag("lethalcover", True) and weapons.lethality() >= _wm_l.LETHAL_LONG_MIN):
            _perc_l.DANGER_M = max(_perc_l.DANGER_M, min(_perc_l.DANGER_HUMAN_M, _perc_l.VIS_M))
            ctx.log(f"LETHAL danger range: an enemy soldier firing toward / targeting a bot counts out to {_perc_l.DANGER_M:.0f} m (weapon ttk <= {_perc_l.DANGER_TTK_S} s)")
    except Exception as e_: ctx.log(f"LETHAL danger range failed {e_!r}")
# s8t334 (USER FH Foy 2026-12-03 19:15: 'Bots seemed to be a little slower in close range engagements' + 'advancing in the open and not utilizing
# cover whilst advancing/concealment (i.e. the forrests on both sides of the road)'; facts at each rule): core.RAY_PRIO (switch 'rayprio', every mod);
# in a lethal mod (L >= weapons.LETHAL_LONG_MIN, FH 2.20): far fights in place / no far hunts (fight.FAR_INPLACE_M / HUNT_MAX_M, 'farsearch'), a
# close visible fight ignores far danger (fight.CLOSE_DANGER_M, 'closedanger'); woods (brainlib/conceal.py) for routes ('concealroute') and the
# under-fire reaction ('ufconceal'), an enemy in sight that the bot cannot fight no longer cancels the under-fire reaction ('ufreach'); every mod:
# FSEARCH / FMOVE switch to a close enemy in sight ('closepre'), a return fight keeps its far shooter ('farkeep'). Base game: rayprio, closepre, farkeep.
import brainlib.core as _core34, brainlib.fight as _fm34, brainlib.weapons as _wm34
_core34.RAY_PRIO = _flag("rayprio", True)
try: _L34 = LETHAL_L if LETHAL_L > 1.0 else weapons.lethality()
except Exception: _L34 = 1.0
LETHAL_LONG = _L34 >= _wm34.LETHAL_LONG_MIN
FAR_INPLACE_M_, HUNT_MAX_M_, CLOSE_DANGER_M_ = 120.0, 80.0, 40.0   # [D]
if LETHAL_LONG and _flag("farsearch", True): _fm34.FAR_INPLACE_M, _fm34.HUNT_MAX_M = FAR_INPLACE_M_, HUNT_MAX_M_
if LETHAL_LONG and _flag("closedanger", True): _fm34.CLOSE_DANGER_M = CLOSE_DANGER_M_
UF_REACH = LETHAL_LONG and _flag("ufreach", True)
_fm34.SEARCH_TIMEOUT_FIGHT = _flag("stimeout", True)   # s8t334: a timed-out fight-start search -> fight in place (all mods)
# s8t335 (USER FH Foy 2026-12-03/04, 6 rounds: 'Test done, please analyze and make any tweaks you see necessary'; facts at each rule): close seen targets
# fought in place (fight.CLOSE_SEEN_M, lethal mods, 'closeseen'), the press-count magazine estimate ('presscount'), no far cover try ('farcoverskip'),
# world gravity from slow projectiles only (rounds.RG_SLOW_ONLY, 'rgslow'), FSEARCH aims at its target ('fsearchaim')
_fm34.CLOSE_SEEN_M = 25.0 if (LETHAL_LONG and _flag("closeseen", True)) else None
_fm34.PRESS_COUNT_AIMED = _flag("presscount", True)
_fm34.FAR_COVER_SKIP = _flag("farcoverskip", True)
_fm34.COVER_POSE = _flag("coverpose", True)   # s8t335 review: range_pose leaves the pose to open_move at a cover spot (rule at fight.COVER_POSE)
import brainlib.rounds as _rnd35; _rnd35.RG_SLOW_ONLY = _flag("rgslow", True)
import brainlib.move as _mv35; _mv35.WEDGE_ROT = _flag("wedgerot", True)
import brainlib.gunner as _gun35; _gun35.IND_LEAD_SKIP = _flag("indleadskip", True)
FSEARCH_AIM = _flag("fsearchaim", True)
# s8t336 (USER 2026-12-04 'Yes, look into them' - the Foy stuck spots; facts at each rule): pit jumps (move.PIT_JUMP, 'pitjump'), wedge links by jump count
# (move.WEDGE_SORT_N, 'wedgesortn'), a wedged man scans again (move.RESCAN_S, 'rescan'), no fall learned as a jump (move.JUMP_FALL, 'jumpfall'), the open-cell
# walk out of a blocked cell instead of 'standing on an exit' (nav3d.BLK_WALK, 'n3dblkwalk'), learned swim exits only where a route starts (nav.SX_FIN, 'swimexitfin')
_mv35.PIT_JUMP = _flag("pitjump", True); _mv35.WEDGE_SORT_N = _flag("wedgesortn", True); _mv35.RESCAN_S = 15.0 if _flag("rescan", True) else None; _mv35.JUMP_FALL = _flag("jumpfall", True)
import brainlib.nav3d as _n3d36; _n3d36.BLK_WALK = _flag("n3dblkwalk", True)
navmod.SX_FIN = _flag("swimexitfin", True)
LASTOPEN_ALL = _flag("lastopenall", True)   # rule at bld_rescue (RES_IDLE_S block)
ctx.log(f"S8T336: pit jumps {_mv35.PIT_JUMP}, wedge links by jump count {_mv35.WEDGE_SORT_N}, rescan every {_mv35.RESCAN_S} s, falls not learned {_mv35.JUMP_FALL}, blocked-cell exit walk {_n3d36.BLK_WALK}, swim exits need a route {navmod.SX_FIN}, last open cell in every state {LASTOPEN_ALL}, map reload {SLOW_RELOAD}")
ctx.log(f"S8T335:close seen in place within {_fm34.CLOSE_SEEN_M} m, press count aimed {_fm34.PRESS_COUNT_AIMED}, far cover try skipped {_fm34.FAR_COVER_SKIP}, cover pose {_fm34.COVER_POSE}, gravity samples slow only {_rnd35.RG_SLOW_ONLY}, rotated wedge jumps {_mv35.WEDGE_ROT}, mortar lead skip {_gun35.IND_LEAD_SKIP}, FSEARCH aim {FSEARCH_AIM}")
if LETHAL_LONG: ctx.log(f"LETHAL s8t334: ray priority {_core34.RAY_PRIO}, far fights in place beyond {_fm34.FAR_INPLACE_M} m / hunts within {_fm34.HUNT_MAX_M} m, far danger ignored in a close fight within {_fm34.CLOSE_DANGER_M} m, ufreach {UF_REACH}")
import brainlib.weapons as weapons_mod   # v48z11: ttk model for flank_decide
flank_meta = {}   # v48z11: botIdx -> (cp, main bearing, via angle, initial via path length) of its current flank
def _cmdround(i, b, cp):   # s8t490 CMDFRONT: on his way to a point behind another enemy point (then the way round it, not the leader's or the usual lanes)
    f = getattr(ctx, "cmd_front", None); return f is not None and f.lane(b, cp, hits.team.get(i), NAV) is not None
def _plen(b, path, via):   # v48z9: walking length of a via path (straight distance when there is none)
    if not path: return math.hypot(via[0] - b["x"], via[1] - b["z"])
    pts = [(b["x"], b["z"])] + list(path); return sum(math.dist(pts[n], pts[n + 1]) for n in range(len(pts) - 1))
from brainlib.sense3d import Sense3D, survey as s3d_survey; s3d = Sense3D(ctx)   # v46a 3D sensing (phase 1: scans + log only)
from brainlib.nav3d import Nav3D; import brainlib.nav3d as nav3d_mod; nav3d = Nav3D(ctx, NAV)   # v47a phase 2: own-ray 3D graph + descend controller for upper storeys
if NAV is not None and _flag("navlearn_auto", True):   # v54d: building / through-building links learned blocked in earlier rounds
    try:
        from brainlib.navauto import load_bld as _bld_load; _bld_load(nav3d, NAV, log=ctx.log)
    except Exception as e_: ctx.log(f"NAVLEARN building load failed {e_!r}")
import brainlib.spots as spots_mod
if _flag("spots", False) and nav3d_mod.PRE:   # v48n: holders may take WINDOW spots (Maps/<level>/spots.bin, tools/spotgen.py); spots.txt '1' = on
    holds.spots = spots_mod.load(HERE, nav3d_mod.PRE); ctx.log(f"SPOTS {nav3d_mod.PRE}: " + (f"{holds.spots.n} spots loaded" if holds.spots else "spots.bin missing"))
def _dcload():
    """s8t441 DOORCHECK (switch doorcheck): Maps/<level>/doors.json -> nav3d.pg.doorcells"""
    try: from brainlib import doorcells as _dcm; nav3d.pg.doorcells = _dcm.load(os.path.dirname(NAV.path), nav3d.pg.n, ctx.log)
    except Exception as _e: ctx.log(f"DOORCHECK failed: {_e!r}")
def _door_k(dr_):
    """s8t441: the open cell of a street door (node, x, y, z)"""
    dc_ = getattr(nav3d.pg, "doorcells", None)
    if dc_ and dr_[0] in dc_:
        from brainlib import doorcells as _dcm
        return _dcm.cell(dc_, NAV, dr_[0], dr_[1], dr_[3], 2)
    return NAV.open_k(dr_[1], dr_[3], 2)
nav3d.dead_exits()   # s8t500 DEADEXIT
NAV.swim_graph = lambda: nav3d.pg   # s8t510 SWIMFENCE: floor heights beside the water
if holds.spots is not None and nav3d.pg is not None:   # v49r: unreachable spots never picked; buildings are left through street doors
    _dcload(); spots_mod.attach_doors(holds.spots, nav3d.pg, NAV, ctx); nav3d.exits = {d[0] for dl in holds.spots.doors for d in dl}
fighter.spots = holds.spots   # v49b: window spots for fights from upper floors (None when spots.txt is '0')
HOLD_BWALK_S = 45.0   # [D] v48n: give up walking to a building spot after this long (2D walk + stairs)
nav3d.team_of = hits.team.get   # v47n: teammates for stair yielding / failure logging
NAV3D = True
# v59z32 (USER 2026-11-06: 'make the brain pick up building data as soon as it finishes mid-round'). FACT s8t62 [V logs]: Iwo Jima's slow stage
# (building interiors nav_bld.bin, cover spots spots.bin, building links in nav_<key>.bin) finished at 01:29:03, 6 min into the round; the
# brain loads map data only at start ('NAV3D PRE map Iwo_Jima NOT loaded ... own-ray navigation', 'spots.bin missing') -> none of it was
# used. Now, while something is missing and Maps/<key>/build.json says the slow stage is done, every BLD_HOT_S the brain loads what is there:
# the building graph (+ learned building-route blocks), the cover spots (+ doors), and the walking map with building links (same grid size:
# swapped in place, so every module keeps its reference; this round's learned cells are kept) [D]
BLD_HOT_S = 10.0
def _nav_mt():
    try: return os.path.getmtime(os.path.join(HERE, "Maps", str(LEVEL), f"nav_{str(LEVEL).lower()}{'' if _flag('bldroutes', True) else '_nolinks'}.bin"))
    except OSError: return None
# s8t444 HOTRULES (USER 2026-12-14 Charlie Don't Surf test, pics 1-2: 'noticed bots getting stuck on the buildings. Maybe this is just because the building
# generation wasn't done yet?'). FACTS [V round 20:54 log + replay_20261214-205457]: first launch of the map - the build finished at 20:56:33; the start
# applied the map rules at 20:55:27 with no geo_walls.json yet (written 20:56:27); BLDHOT swapped in the walking-map file at 20:56:43 (baked 20:55:58,
# before the geometry walls) and never applied the rules again: the 8 stilt huts (vhouse02: floor 4 m up on rows of posts; geo_walls.json walls ~96 cells
# under each) stayed OPEN on the walking map all round - routes ran under them and men pressed against the hut sides (replay: still samples along the hut
# edges, none inside; 1209 of 11981 on-foot bot-s stuck, the top spots at the huts). RULE [D] (switch hotrules): when a map rule file (geometry walls,
# obstacles, traps, deck rim) is newer than at the start, or the walking map was swapped in mid-round, the rules are applied again to the live
# walking map (navauto.apply_and_bake: the start's own rule, a background bake for the next round) and every point field is rebuilt from the live grid
# in slices (nav.regrid). 0 = as before.
HOTRULES_ON = _flag("hotrules", True)
_HR_FILES = ("geo_walls.json", "obstacles.json", "traps.json", "deck_rim.json")   # navrules evidence written by the map build (doors.json: breach's own cache)
def _rules_mt():
    if NAV is None or not getattr(NAV, "path", None): return 0.0
    d_ = os.path.dirname(NAV.path); m_ = 0.0
    for f_ in _HR_FILES:
        try: m_ = max(m_, os.path.getmtime(os.path.join(d_, f_)))
        except OSError: pass
    return m_
_bld_hot = {"t": 0.0, "mt": _nav_mt(), "start_pg": nav3d.pg is not None, "rmt": _rules_mt()}   # walking map file as loaded at start; the building map was there at start
# (the walking map is re-read only when the brain started WITHOUT the building map - a background navlearn bake also rewrites it on built maps)
def bld_hotload(now):
    if now - _bld_hot["t"] < BLD_HOT_S or not LEVEL_INFO: return
    _bld_hot["t"] = now
    want_sp = _flag("spots", False) and nav3d_mod.PRE
    bldf = os.path.join(HERE, "Maps", str(nav3d_mod.PRE), "nav_bld.bin") if nav3d_mod.PRE else None
    need_pg = nav3d.pg is None and bldf is not None and os.path.exists(bldf)
    need_sp = bool(want_sp) and holds.spots is None and os.path.exists(os.path.join(HERE, "Maps", str(nav3d_mod.PRE), "spots.bin"))
    mt_ = _nav_mt(); need_nav = not _bld_hot["start_pg"] and NAV is not None and mt_ is not None and _bld_hot["mt"] is not None and mt_ > _bld_hot["mt"] + 1.0
    need_rules = HOTRULES_ON and NAV is not None and _rules_mt() > _bld_hot["rmt"] + 1.0   # s8t444 HOTRULES
    if not (need_pg or need_sp or need_nav or need_rules): return
    try:
        from brainlib import mapauto as _ma
        if not _ma.status(HERE, LEVEL_INFO["key"], LEVEL_INFO)["slow"]: return
    except Exception: return
    t0 = time.time(); done = []
    try:
        if need_nav:
            _bld_hot["mt"] = mt_
            n2 = navmod.load(HERE, level=LEVEL, links=_flag("bldroutes", True))
            if n2 is not None and hasattr(n2, "real_costs"): n2.real_costs()   # s8t506 BRIDGECOST
            if n2 is not None and n2.w == NAV.w and n2.h == NAV.h and n2.x0 == NAV.x0 and n2.z0 == NAV.z0:
                learned_ = NAV.learned; NAV.__dict__.update(n2.__dict__); NAV.learned = learned_; NAV._build_pen(); done.append("walking map with building links")
                try:   # s8t366 review (c): the kept table gets the wading cost of the rebuilt file (MAPGEN 28 bldlinks writes this file mid-round)
                    if hasattr(NAV, "wade_sync") and NAV.wade_sync(): done.append("wading cost")
                except Exception: ctx.inc("nav_wade_sync_exc")
        if HOTRULES_ON and NAV is not None and (need_rules or need_nav):   # s8t444 HOTRULES: the map rules again on the live walking map, every field rebuilt
            _bld_hot["rmt"] = _rules_mt()
            try:
                from brainlib.navauto import apply_and_bake as _hr_ab
                n_hr = _hr_ab(NAV, HERE, log=ctx.log); NAV._build_pen(); ctx.inc("bld_hot_rules")
                if hasattr(NAV, "regrid"): NAV.regrid(why="map rules of a build that finished mid-round", log=ctx.log)
                done.append(f"map rules applied again ({n_hr[0]} cells newly blocked), every point field rebuilt in slices")
            except Exception as e_: ctx.inc("bld_hot_rules_exc"); ctx.log(f"BLDHOT map rules failed {e_!r}")
        if need_pg:
            from brainlib.navgraph import NavGraph
            nav3d.pg = NavGraph(os.path.join(HERE, "Maps", nav3d_mod.PRE, "nav_bld.bin")); nav3d_mod.extra_links(nav3d.pg, os.path.join(HERE, "Maps", nav3d_mod.PRE)); nav3d.pg.live(); done.append(f"building map {nav3d.pg.n} nodes")
            try:
                from brainlib.navauto import load_bld as _bld_load; _bld_load(nav3d, NAV, log=ctx.log)
            except Exception as e_: ctx.log(f"NAVLEARN building load failed {e_!r}")
            nav3d.dead_exits()   # s8t500 DEADEXIT
        if need_sp:
            holds.spots = spots_mod.load(HERE, nav3d_mod.PRE)
            if holds.spots is not None:
                if nav3d.pg is not None: _dcload(); spots_mod.attach_doors(holds.spots, nav3d.pg, NAV, ctx); nav3d.exits = {d[0] for dl in holds.spots.doors for d in dl}
                fighter.spots = holds.spots; done.append(f"{holds.spots.n} cover spots"); _udspot_mark(holds.spots)   # s8t459 UDSPOT
    except Exception as e_:
        ctx.inc("bld_hot_exc"); ctx.log(f"BLDHOT failed {e_!r} - next try in 5 min"); _bld_hot["t"] = now + 300.0; return
    if done: ctx.inc("bld_hot"); ctx.log(f"BLDHOT loaded mid-round: {', '.join(done)} in {time.time() - t0:.1f} s"); _status(f"building data loaded mid-round ({', '.join(done)})")
# v47b TEST MODE (user 16:47: test the vision navigation by sending bots to places they could not reach - into / up buildings):
# file goto3d.txt = 'x floor_y z n' -> the n bots with the shortest walk to the nearest open pathmap cell go there (2D), then find
# their own way to the point with nav3d. Logs GOTO3D lines; a bot that reaches the point holds there.
from brainlib.gunner import Gunner; gunner = Gunner(ctx, perc, hits, HERE, nav3d_mod.PRE or "Stalingrad")   # v50a
rounds.on_impact = gunner.on_impact   # v59z184: plane gunners learn the directions in which their rounds stop at their own plane
rounds.__dict__.setdefault("round_hooks", []).append(gunner.on_round)   # s8t446 GUNMUZZLE: guns learn where their rounds start
import brainlib.gunner as _gunmod; _gunmod.TANKMG_INF = _flag("tankmg_inf", True)   # v59z48 switch tankmg_inf: tank MGs soldiers first, low / near planes only
hits.gunners = gunner.st   # v50c: count hits scored from guns (gun_hits)
from brainlib.gunuse import GunUse, BOT_COOL_S as GUN_BOT_COOL_S
GUNUSE_ON = _flag("gunuse", True)   # v50b: bots take a gun only when their team knows enemies inside its arc (brainlib/gunuse.py); gunuse.txt '0' = off
gunuse = GunUse(ctx, perc, hits, gunner, NAV, mover, lambda i: (ctx.send(f"ctl {i} 0 0 {CTL_MS}"), mv_stop(i)))
def _gun_expect(team, gx, gz, now):   # v59z80 (gunuse.expected): where a DEFENDING team expects the enemy from, seen from a gun - the commander's threat point of the gun's nearest own point
    cm = globals().get("commander")
    if cm is None or not cm.active.get(team) or NAV is None: return None
    own = getattr(cps, "owner", {}) or {}; best = None
    for c, p in (NAV.cps or {}).items():
        if own.get(c) != team: continue
        d = math.hypot(p[0] - gx, p[1] - gz)
        if d <= _gumod.EXPECT_CP_M and (best is None or d < best[0]): best = (d, c)
    if best is None: return None
    r = cm._threat_brg_cached(team, best[1], now)
    return r[1] if r else None
# v59z115 WHEN A GUN IS WORTH A MAN (USER 2026-11-17 on the v59z114 rule 'a seen target or a known one within 120 m': 'It should instead be if you're
# defending a point, man the guns as they're defensive weapons. Or, if the bots believe the enemy is coming from a certain direction and the gun
# will be useful in stopping them (i.e. a counter attack or as support fire), they should man them. What I noticed last night were bots idling on
# guns that were no longer relevant to the fight'. FACTS [V round 2]: bot3 / bot14 sat 7.4 / 6.3 min in the Wz36 guns of the lumber mill their
# team had taken, squads on the attack elsewhere, their targets soldiers known 222-410 m away; [V code] the v59z80 'expected approach' rule
# took only kind 'mg' with the threat point 5 deg INSIDE the arc - a gun with +-5 deg of traverse (Wz36 [V data]) could never pass it).
# A gun is worth a man for one of three reasons [D]:
#   WORK      - gunner.step: a target it sees, a known one within GUN_KNOWN_KEEP_M, an aircraft (v59z114, unchanged);
#   SUPPORT   - the commander's threat at the gun's own point (within EXPECT_CP_M) is LIVE - enemy armour within GUN_ARMOUR_M of the gun or
#               known enemies within GUN_SUPPORT_M - and lies in the gun's arc (a counter attack / support fire), whatever the man's squad does;
#   DEFENCE   - a squad (the man's own, once he sits in it) has the task to defend / reinforce / garrison that point and the direction the
#               enemy is expected from lies in the arc.
# No reason -> the idle rule takes him out (IDLE_S). Arc test: 5 deg inside the limits; a gun with less than 40 deg of traverse counts
# GUN_ARC_SLACK deg outside them (the hull / trail can be turned by the next man, and the threat point is an estimate).
GUN_SUPPORT_M, GUN_ARMOUR_M, GUN_ARC_SLACK = 200.0, 300.0, 20.0
_gun_thr = {}
def _gun_hfn():   # s8t369 GUNPITCH: terrain height (x, z) -> y from the vehicle map's heightmap, None without one
    vn_ = getattr(globals().get("crew"), "vn", None)
    return getattr(vn_, "h_in", None)
def _gun_reason(team, inf, i, now):
    cm = globals().get("commander")
    if cm is None or not cm.active.get(team) or NAV is None or not inf: return None
    gx, gz = inf["pos"][0], inf["pos"][2]; own = getattr(cps, "owner", {}) or {}; best = None
    for c, p in (NAV.cps or {}).items():
        if own.get(c) != team: continue
        d = math.hypot(p[0] - gx, p[1] - gz)
        if d <= _gumod.EXPECT_CP_M and (best is None or d < best[0]): best = (d, c)
    if best is None: return None
    cp = best[1]; c_ = _gun_thr.get((team, cp))
    if c_ is None or now - c_[0] > 2.0:
        try: c_ = (now,) + tuple(cm._threat(team, cp, now))
        except Exception: c_ = (now, None, None)
        _gun_thr[(team, cp)] = c_
    T, why = c_[1], str(c_[2] or "")
    if T is None: return None
    d = math.hypot(T[0] - gx, T[1] - gz); rel = (math.degrees(math.atan2(T[0] - gx, T[1] - gz)) - inf["yaw"] + 180.0) % 360.0 - 180.0
    m = 5.0 if inf["hi"] - inf["lo"] >= 40.0 else -GUN_ARC_SLACK
    if d < _gumod.EXPECT_MIN_M or not (inf["lo"] + m <= rel <= inf["hi"] - m): return None
    arc_ = bool(inf.get("arc"))   # s8t502 HOWITZER (brainlib/howitzer.py): within what its elevations reach
    if arc_ and not inf["rmin"] <= d <= inf["rmax"]: return None
    if not gunuse.pitch_ok(inf, T[0], T[1], _gun_hfn()): return None   # s8t369 GUNPITCH (rules at gunuse.GUNPITCH_ON): the threat inside the gun's pitch range
    if why.startswith("enemy ") and (arc_ or d <= GUN_ARMOUR_M): return f"support fire - {why} {d:.0f} m off in its arc"
    if "known enemies" in why and (arc_ or d <= GUN_SUPPORT_M): return f"support fire - {why} {d:.0f} m off in its arc"
    if i is not None: s_ = cm.squad_of(i); dfd = bool(s_ and s_.get("task") and s_["task"][0] != "attack" and s_["task"][1] == cp)
    else: dfd = any(q.get("task") and q["task"][0] != "attack" and q["task"][1] == cp for q in (cm.sq.get(team) or {}).values())
    if dfd: return f"defence of {cp} - the expected approach ({why or 'unknown'}) is in its arc"
    return None
# s8t344 SUPPORT FIRE (rules at brainlib/gunuse.py SUPPORT_ON, switch gunsupport): the nearest point this team ATTACKS (a commander squad's task, a point
# the team does not hold) within the gun's soldier range (info rmin..rmax, at least EXPECT_MIN_M) and arc (the _gun_reason arc test; a full-turn gun any
# bearing), not where the map build's asset audit found terrain in the line of fire (ASSETS.los False; no assets.json / not tested -> allowed)
ASSETS = None   # brainlib/assets.py (tools/assetaudit.py -> assets.json), loaded below
def _gun_support(team, inf, now):
    """-> (why, cp, x, z) or None"""
    cm = globals().get("commander")
    if cm is None or not cm.active.get(team) or NAV is None or not inf: return None
    att = {q["task"][1] for q in (cm.sq.get(team) or {}).values() if q.get("task") and q["task"][0] == "attack"}
    if not att: return None
    gx, gz = inf["pos"][0], inf["pos"][2]; own = getattr(cps, "owner", {}) or {}; best = None
    rmin, rmax = max(float(inf.get("rmin") or 0.0), _gumod.EXPECT_MIN_M), float(inf.get("rmax") or _gumod.GUN_MAX_M)
    m = 5.0 if inf["hi"] - inf["lo"] >= 40.0 else -GUN_ARC_SLACK
    for c in att:
        p = (NAV.cps or {}).get(c)
        if not p or own.get(c) == team: continue
        d = math.hypot(p[0] - gx, p[1] - gz)
        if not rmin <= d <= rmax: continue
        if not inf.get("full"):
            rel = (math.degrees(math.atan2(p[0] - gx, p[1] - gz)) - inf["yaw"] + 180.0) % 360.0 - 180.0
            if not (inf["lo"] + m <= rel <= inf["hi"] - m): continue
        if not gunuse.pitch_ok(inf, p[0], p[1], _gun_hfn()): continue   # s8t369 GUNPITCH: the attacked point inside the gun's pitch range
        los_ = None
        if ASSETS is not None:
            try: los_ = ASSETS.los(team, inf["pos"], c)
            except Exception: los_ = None
        if los_ is False and not inf.get("arc"): ctx.inc("gun_sup_nolos"); continue
        if best is None or d < best[0]: best = (d, c, los_, p[0], p[1])
    if best is None: return None
    return (f"support fire at {best[1]} {best[0]:.0f} m (the team attacks it{'; line of fire in the map build' if best[2] else ''})", best[1], best[3], best[4])
_how_fl = {}
def _how_flags(team, now):
    """s8t502 HOWITZER: the flags the team attacks and does not hold -> [(name, x, y, z)] (an arc gun with no known enemy in reach shells them)"""
    c_ = _how_fl.get(team)
    if c_ is not None and now - c_[0] < 2.0: return c_[1]
    out = []; cm = globals().get("commander"); own = getattr(cps, "owner", {}) or {}; h_ = _gun_hfn()
    if cm is not None and cm.active.get(team) and NAV is not None:
        for c in {q["task"][1] for q in (cm.sq.get(team) or {}).values() if q.get("task") and q["task"][0] == "attack"}:
            p = (NAV.cps or {}).get(c)
            if p and own.get(c) == 3 - team: out.append((c, p[0], (h_(p[0], p[1]) if h_ is not None else None), p[1]))
    _how_fl[team] = (now, out); return out
def _gun_watch(i, now):   # v59z80: the mounted bot's gun still has a reason to be manned -> it stays on watch (gunner idle rule); v59z115: _gun_reason
    s_ = gunner.st.get(i); sp_ = s_.get("sp") if s_ else None
    # s8t332 (FH Foy: the 88 / Flak38 vehicle guns had no stay reason - see gunuse FULLARC_ON): a level-firing coast / aa vehicle gun (its row is re-made
    # every gunuse sync, so it is found by its vehicle root) keeps its man while its point needs it, like a map MG
    if not sp_ and _gumod._G27.DUAL_ON:   # s8t431 (FACT [V bf42brain.log 13:53:45-13:54:10]: men who start the round in a factory's flak gun, 'mounted gun at ?' - no gun row yet - left it
        try: W_ = gunner.seat_of(i)[0]; gi0_ = (gunuse.__dict__.get('_vg_idx') or {}).get(W_['root']) if W_ is not None else None   # after 'idle 25 s'): their gun by its vehicle
        except Exception: gi0_ = None
        if gi0_ is not None and 0 <= gi0_ < len(gunner.map or []): sp_ = gunner.map[gi0_]; ctx.inc('gun_watch_byveh')
    if not sp_: return False
    if sp_.get("veh"):
        gi_ = (gunuse.__dict__.get("_vg_idx") or {}).get(sp_["veh"]) if _gumod.FULLARC_ON else None
        if gi_ is None: return False
    elif sp_ not in (gunner.map or []): return False
    else: gi_ = gunner.map.index(sp_)
    t_ = hits.team.get(i); inf_ = gunuse.info(gi_, t_)
    if not inf_: return False
    if _gumod.OBJAA_ON and gunuse.objaa(t_, inf_): return True   # s8t372 OBJAA: an AA gun by an own objective target stays manned
    if _gumod.MGNEST_ON and gunuse.nest_craft(inf_, t_, now): ctx.inc("gun_watch_nest_craft"); return True   # s8t461 MGNEST (rules at gunuse.MGNEST_ON): a loaded craft heading for its beach
    land_ = gunuse.land_gun(inf_); sup_ok_ = _gumod.SUPPORT_ON and gunuse.support_gun(inf_)   # s8t344: + vehicle mortars for support
    if not land_ and not sup_ok_: return False
    r_ = _gun_reason(t_, inf_, i, now) if land_ else None
    if not r_ and sup_ok_:   # s8t344 SUPPORT: the point the team attacks - while a SEEN target came within SUP_IDLE_S of the mount / last sighting
        sp44_ = _gun_support(t_, inf_, now)
        if sp44_:
            if now - max(float(s_.get("seen_t") or 0.0), float(s_.get("t0") or now)) > _gumod.SUP_IDLE_S:
                gunuse.sup_cool[(t_, gi_)] = now + _gumod.SUP_COOL_S; ctx.inc("gun_sup_idle_leave")
                if ctx.rn("gun_sup_idle_leave") <= 30: ctx.log(f"GUNWATCH bot{i} leaves gun {gi_}: {sp44_[0]} but no target seen for {_gumod.SUP_IDLE_S:.0f} s - support there rests {_gumod.SUP_COOL_S:.0f} s for team {t_}")
                return False
            r_ = sp44_[0]; ctx.inc("gun_sup_watch")
    if r_ and s_ is not None and s_.get("why_log") != r_[:16]:
        s_["why_log"] = r_[:16]; ctx.inc("gun_watch_reason")
        if ctx.rn("gun_watch_reason") <= 60: ctx.log(f"GUNWATCH bot{i} stays on its gun: {r_}")
    return bool(r_)
def _gun_atk_idle(i, now):
    """s8t450 ATKGUN (rules at gunuse.ATKGUN_ON): a man of a team that bleeds tickets sits in a map / vehicle gun that has seen no target for
    ATK_IDLE_S since he mounted / last saw one -> he leaves, that gun rests ATK_REST_S for his team. -> leave reason / None"""
    s_ = gunner.st.get(i)
    if not s_ or now - max(float(s_.get("seen_t") or 0.0), float(s_.get("t0") or now)) <= _gumod.ATK_IDLE_S: return None
    if now - float(s_.get("atk_chk") or -1e9) < 2.0: return None
    s_["atk_chk"] = now; t_ = hits.team.get(i)
    if t_ not in (1, 2) or not gunuse.atk_team(t_, now): return None
    gi_ = gunuse.gun_index(i)
    if gi_ is None: return None   # a ship / own vehicle seat - not a map gun
    gunuse.atk_rest[(t_, gi_)] = now + _gumod.ATK_REST_S; ctx.inc("gun_atk_idle_leave")
    if ctx.rn("gun_atk_idle_leave") <= 40: ctx.log(f"GUNWATCH bot{i} leaves gun {gi_}: team {t_} bleeds tickets and the gun saw no target for {_gumod.ATK_IDLE_S:.0f} s - it rests {_gumod.ATK_REST_S:.0f} s for team {t_}")
    return f"bleeding team: no target seen for {_gumod.ATK_IDLE_S:.0f} s"
def _gun_sup_idle(i, now):
    """s8t344 verify (FACT [V session scratchpad t344\\rv2\\rv_supidle.py, the real Gunner.step]: the gunner calls the watch only when its 'active' is older
    than IDLE_S, and a coast-kind cannon (the Stalingrad howitzer, Defguns, BF1918 field guns) refreshes 'active' on any KNOWN enemy within 300 m - with a
    known, unseen defender at the docks the support gunner sat 400 s+, never fired (gun_nofire_mg_unseen), kept his team's support share and the gun never
    rested). Called by gun_tick every tick: a man SENT for support (gunuse.sup_by) who sits in that gun and has seen no target for SUP_IDLE_S since he
    mounted / last saw one leaves - unless the gun has its own reason (_gun_reason: a threat / a defended point in its arc) - and that team's support at
    that gun rests SUP_COOL_S. -> leave reason / None"""
    gi_ = gunuse.sup_by.get(i)
    if gi_ is None or not _gumod.SUPPORT_ON or not gunuse._in_gun(i, gi_): return None
    s_ = gunner.st.get(i)
    if not s_ or now - max(float(s_.get("seen_t") or 0.0), float(s_.get("t0") or now)) <= _gumod.SUP_IDLE_S: return None
    if now - float(s_.get("sup_chk") or -1e9) < 2.0: return None
    s_["sup_chk"] = now; t_ = hits.team.get(i); inf_ = gunuse.info(gi_, t_)
    if inf_ and gunuse.land_gun(inf_) and _gun_reason(t_, inf_, i, now): ctx.inc("gun_sup_idle_reason"); return None
    gunuse.sup_cool[(t_, gi_)] = now + _gumod.SUP_COOL_S; gunuse.sup_by.pop(i, None); ctx.inc("gun_sup_idle_leave")
    if ctx.rn("gun_sup_idle_leave") <= 30: ctx.log(f"GUNWATCH bot{i} leaves gun {gi_}: sent for support but no target seen for {_gumod.SUP_IDLE_S:.0f} s - support there rests {_gumod.SUP_COOL_S:.0f} s for team {t_}")
    return f"support: no target seen for {_gumod.SUP_IDLE_S:.0f} s"
import brainlib.gunuse as _gumod; _gumod.EXPECT_ON = _flag("gunexpect", True); gunuse.expect = _gun_expect; gunuse.reason_fn = _gun_reason; gunner.watch_fn = _gun_watch
gunuse.owner_fn = lambda: getattr(cps, "owner", {}) or {}   # s8t336 (gunuse.ENEMY_CP): who holds which point
gunner.arc_flags = _how_flags; gunner.arc_h = lambda x, z: (_gun_hfn() or (lambda a, b: None))(x, z)   # s8t502 HOWITZER
gunuse.support_fn = _gun_support   # s8t344 (gunuse SUPPORT_ON)
if _LVL39 and _flag("assetaudit", True):   # s8t344: the map build's asset audit (brainlib/assets.py; switch assetaudit)
    try:
        from brainlib import assets as _as44
        ASSETS = _as44.load(_LVL39, log=ctx.log)
        if ASSETS is None: ctx.log("ASSETS no assets.json of this generator yet (the map build's asset audit writes it) - the support rule runs without its line-of-fire table")
        else:
            for _l44 in ASSETS.start_lines(): ctx.log(_l44)
            def _as44_use(what, i, w, outcome, why, now):
                if outcome == "mounted" and w and (w.get("inf") or {}).get("pos"): ASSETS.note_use(w["inf"]["pos"][0], w["inf"]["pos"][2])
            gunuse.listeners.append(_as44_use)
    except Exception as e_: ASSETS = None; ctx.log(f"ASSETS load failed {e_!r}")
try:   # s8t337 (trapuse): guns the trap audit found no soldier-body way to - no gun walk / spawn job
    from brainlib.trapuse import shut_guns as _sg37; gunuse.shut_pts = _sg37(TRAPS) if TRAPS and _flag("trapshut", False) else []   # review: report only by default (switch trapshut)
except Exception: gunuse.shut_pts = []
try:   # s8t509 OWNFLOOR (rules in brainlib/ownfloor.py)
    from brainlib import ownfloor as _of09; own_floor = _of09.OwnFloor(ctx) if _of09.OWNFLOOR_ON else None
except Exception as e_: own_floor = None; ctx.log(f"OWNFLOOR not loaded {e_!r}")
try:   # s8t498 GUNTRAP (rules in brainlib/guntrap.py): guns whose way out is a wall
    from brainlib.guntrap import GunTrap as _GT98; guntrap = gunner.trap = _GT98(ctx, os.path.dirname(NAV.path) if NAV is not None else None, gunuse)
    if guntrap.g: ctx.log(f"GUNTRAP {len(guntrap.g)} guns known on this map, {sum(1 for e_ in guntrap.g if guntrap._bad(e_))} of them let nobody out")
except Exception as e_: guntrap = None; ctx.log(f"GUNTRAP not loaded {e_!r}")
# v52 (step 6, USER 2026-11-01): vehicles for infantry (brainlib/vehicles.py), engineer kit (brainlib/engineer.py), medic seek, grenades v52
VEH_ON, ENG_ON, MEDSEEK_ON = _flag("vehicles", True), _flag("engineer", True), _flag("medicseek", True)   # vehicles.txt / engineer.txt / medicseek.txt
HEALGO_DY_M = 4.0   # [D] v59z219: a patient this much higher / lower is sought only over plain ground (_same_ground)
MEDSEEK_M, HEALGO_MAX_S = 25.0, 20.0   # [D] v52: a medic walks to a hurt teammate within 25 m; gives up after 20 s
from brainlib.vehicles import Vehicles, VehFight
try:   # v53x (USER 2026-11-01: supply data built automatically for any map that is loaded): no supply_points yet -> read the level archives
    from brainlib.supplyauto import build as _supply_build; _supply_build(HERE, nav3d_mod.PRE or LEVEL, log=ctx.log)
except Exception as e_: ctx.log(f"SUPPLYAUTO failed {e_!r}")
veh = Vehicles(ctx, hits, human, perc, HERE, nav3d_mod.PRE or "Stalingrad")
from brainlib.vehfire import VehFire; perc.vfire = VehFire(ctx, hits, perc, veh); rounds.__dict__.setdefault("round_hooks", []).append(perc.vfire.on_round)   # s8t495 VEHFIRE: rounds of vehicles' guns count as being shot at
ctx.vehmod = veh   # v59z95: move.py stuck learning asks where the vehicles stand
ctx.gunuse = gunuse   # v59z84: naval.shore_guns (ships keep out of the coastal guns' arcs)
gunner.veh = veh; gunuse.veh = veh   # v57: AT guns (Pak 40 / AT25) aim at / are manned for the enemy vehicles their side sees
vfight = VehFight(ctx, veh, weapons, items, fighter, mover, cover_jobs, COVER_PENDING, NAV, perc, hits, _fm)
HAZ_ON = _flag("hazards", True)   # v54 (USER 2026-11-02: infantry avoid barbed wire and vehicles): brainlib/hazards.py; hazards.txt '0' = off
if HAZ_ON:
    try:
        from brainlib.hazards import Hazards, load_wires
        ctx.hazards = Hazards(ctx, veh, NAV, load_wires(HERE, nav3d_mod.PRE or LEVEL, log=ctx.log), (veh.data or {}).get("vehicles"))
        ctx.hazards.hfn = lambda x_, z_: crew.vn.height(x_, z_) if crew.vn is not None else 1e9   # s8t506 UNDERWIRE (no terrain: never 'over him')
        ctx.mv_filter = ctx.hazards.mv_filter
    except Exception as e_: ctx.log(f"HAZARDS failed {e_!r}")
from brainlib.engineer import Engineer
engineer = Engineer(ctx, veh, items, weapons, NAV, mover, perc, hits, cps, _fm)
CREW_ON = _flag("crew", True)   # v53 (step 7, USER 2026-11-01): brain-driven vehicles - boarding, driving, guns, doctrine (brainlib/crew.py); crew.txt '0' = off
try:   # v54d (USER: learned behaviour applies at every new round by itself): launch offsets + steer / turret calibration from earlier rounds
    from brainlib import learnstore as _ls; _ls.load(ctx, HERE, log=ctx.log, lvl=os.path.basename(LVL_DIR).lower() if LVL_DIR else None)
except Exception as e_: ctx.log(f"LEARNED load failed {e_!r}")
from brainlib.crew import Crew; import brainlib.crew as crew_mod   # v59z133 crew_mod.JEEP_EJECT_V
import brainlib.vdrive as vdrive_mod; vdrive_mod.ON = _flag("vdrive", True)   # v59z215 the vehicle driver (switch vdrive)
import brainlib.crew as crew_mod_c; crew_mod_c.VCLEAR_ON = _flag("vclear", True)   # v59z216 clearance layers + edge guard (switch vclear)
import brainlib.vnav as _vnav422; _vnav422.FINEWALL = _flag("finewall", True)   # s8t422 FINEWALL (before Crew loads the vehicle map)
_vnav422.CLUTTER_ON = _flag("clutter", True)   # s8t423 CLUTTER (rule at vnav.CLUTTER_ON)
if not _vnav422.CLUTTER_ON: _vnav422.WIDE_HALF_M = 1.5
_vnav422.BRIDGEWET_ON = _flag("bridgewet", True)   # s8t423 BRIDGEWET (rule at vnav.BRIDGEWET_ON)
crew = Crew(ctx, veh, perc, hits, NAV, cps, items, mover, HERE, nav3d_mod.PRE or LEVEL)
dodge.crew = crew   # s8t509 SHELLDODGE: the shells' data
crew.blast = blast   # v59z98: the shot at a hidden soldier's cover uses the gun's blast radius
gunner.crew = crew
crew.gunner = gunner   # v59z230: crew.pax_gunseat matches a seat's gun limits (gunner.seat_of); crew.passenger lets a passenger with gun fields fire
_PERS47 = set()   # s8t347: (row, player id) of the person rows logged (PERSON line)
modecheck47 = None   # s8t347 (brainlib/modecheck.py, switch modecheck): modes with the same points told apart by where the game's vehicles stand
if LEVEL_INFO and len(LEVEL_INFO.get("tied") or []) > 1:
    try:
        from brainlib.modecheck import ModeCheck as _MC47; modecheck47 = _MC47(ctx, HERE, LEVEL_INFO, veh, gunner)
        if not modecheck47.on: modecheck47 = None
    except Exception as e_: modecheck47 = None; ctx.log(f"MODECHECK failed {e_!r}")
# v59z227 / s8t327 SPLASH THREAT (brainlib/splash.py, switch splashsp; USER 2026-12-02: '... nor did I see the AI axis infantry spreading out enough at the
# threat of my Pak40 which was killing them'): hits on our men from a splash-gun vehicle (the human's or a bot's), the brain gunners' AT / mortar shells
# (gunner._at_fired) and the human firing a splash gun (human_veh_rec) mark splash zones - ctx.crowded and hold.assign spread the men standing in them
SPLASH_ON = _flag("splashsp", True)
from brainlib.splash import Splash as _Splash, SPLASH_VTS as _SPLASH_VTS, SPLASH_TURRET_HALF_DEG as _SPLASH_TURRET_HALF
splash = _Splash(ctx, hits)
def _splash_gun(v_, team, now, why, at=None):   # v59z227: the cone of splash vehicle v_ firing at team's men - its seat's yaw arc round the hull heading, none -> all round
    lo_, hi_ = -180.0, 180.0
    try:
        yw_ = ((crew.data(v_).get("seats") or [{}])[0] or {}).get("yaw") or {}
        if yw_.get("min") is not None and yw_.get("max") is not None and float(yw_["max"]) - float(yw_["min"]) >= 0.5: lo_, hi_ = float(yw_["min"]), float(yw_["max"])
    except Exception: ctx.inc("splash_arc_exc")
    if at is not None and hi_ - lo_ >= 359.0 and v_.get("x") is not None:   # s8t327: a turret that hit / killed a man at 'at' -> a cone toward him (splash.SPLASH_TURRET_HALF_DEG)
        splash.note_gun(team, ("veh", v_.get("root")), v_["x"], v_["z"], math.degrees(math.atan2(at[0] - v_["x"], at[1] - v_["z"])), _SPLASH_TURRET_HALF, None, now, why); return
    hd_ = math.degrees(math.atan2(v_.get("fx", 0.0) or 0.0, v_.get("fz", 1.0) or 1.0))
    splash.note_gun(team, ("veh", v_.get("root")), v_.get("x"), v_.get("z"), hd_ + (lo_ + hi_) / 2.0, (hi_ - lo_) / 2.0, None, now, why)
def _splash_hit(vi, sh, kind):
    """v59z227: hits.py calls this for every hit on a bot soldier (sh = shooter bot / 'H' / None): a shooter crewing a splash-gun vehicle (splash.SPLASH_VTS)
    -> the victim's place is a splash impact for his team, the vehicle's arc a gun cone, and his team learns of the shooter"""
    if sh is None or not VEH_ON: return
    if sh == "H": v_ = next((q for q in veh.v.values() if "H" in (q.get("crew") or [])), None)
    elif sh in ctx.bots: v_ = veh.v.get(ctx.bots[sh].get("veh"))
    else: return
    if v_ is None or v_.get("vtype") not in _SPLASH_VTS: return
    b_ = ctx.bots.get(vi); tv_ = hits.team.get(vi)
    if b_ is None or b_.get("x") is None or tv_ not in (1, 2): return
    ts_ = (human.team if human is not None else None) if sh == "H" else hits.team.get(sh)   # s8t327 review: friendly fire is no enemy threat (perception.danger skips it too)
    if ts_ not in (1, 2) or ts_ == tv_: ctx.inc("splash_hit_friendly"); return
    now_ = time.time(); splash.note_impact(tv_, b_["x"], b_["z"], now_); ctx.inc("splash_hit")
    try: perc._report(tv_, sh, now_, "hit")   # the round came from the gun: his team learns where it is (a dead man never runs perception.danger, which does this for a living one - v59z59)
    except Exception: ctx.inc("splash_report_exc")
    _splash_gun(v_, tv_, now_, f"{'the human' if sh == 'H' else 'bot' + str(sh)} in {v_.get('name')}", at=(b_["x"], b_["z"]))
from brainlib.splash import in_arc as _splash_in_arc, SPLASH_LOSS_M as _SPLASH_LOSS_M, SPLASH_WOUND_HP as _SPLASH_WOUND_HP
def _splash_loss(tv_, x, z, now_, wound=False):
    """s8t327 review (blocker; rule at splash.SPLASH_LOSS_M): a man of team tv_ killed (wound: hurt) at (x, z) within SPLASH_LOSS_M of a crewed enemy splash
    vehicle and inside its arc -> an impact at him, that gun's cone, and his team learns of its crew (the DLL hit rows carry almost no shell damage)"""
    if not VEH_ON or tv_ not in (1, 2) or x is None: return
    for v_ in list(veh.v.values()):
        cr_ = (v_.get("crew") or []) or (v_.get("pcrew") or [])
        if v_.get("vtype") not in _SPLASH_VTS or not cr_ or v_.get("x") is None or not veh.alive(v_): continue
        c_ = "H" if "H" in cr_ else cr_[0]
        ct_ = (human.team if human is not None else None) if c_ == "H" else hits.team.get(c_)   # the crew's team (a captured gun's row team may be its old owner's [U])
        if ct_ not in (1, 2) or ct_ == tv_: continue
        if c_ != "H" and (gunner.st.get(c_) or {}).get("at") and now_ - ((gunner.st.get(c_) or {}).get("last_fire") or -1e9) > 4.0: continue   # s8t327 review: a brain gunner's AT gun that has not fired within a reload + 1 s did not cause this loss (its shells are noted by gunner._at_fired)
        if (x - v_["x"]) ** 2 + (z - v_["z"]) ** 2 > _SPLASH_LOSS_M ** 2: continue
        lo_, hi_ = -180.0, 180.0
        try:
            yw_ = ((crew.data(v_).get("seats") or [{}])[0] or {}).get("yaw") or {}
            if yw_.get("min") is not None and yw_.get("max") is not None and float(yw_["max"]) - float(yw_["min"]) >= 0.5: lo_, hi_ = float(yw_["min"]), float(yw_["max"])
        except Exception: ctx.inc("splash_arc_exc")
        if wound and hi_ - lo_ >= 359.0: continue   # wounds: narrow-arc guns only
        hd_ = math.degrees(math.atan2(v_.get("fx", 0.0) or 0.0, v_.get("fz", 1.0) or 1.0))
        if not _splash_in_arc(v_["x"], v_["z"], hd_, lo_, hi_, x, z): continue
        splash.note_impact(tv_, x, z, now_); ctx.inc("splash_wound" if wound else "splash_loss")
        _splash_gun(v_, tv_, now_, f"{'the human' if c_ == 'H' else 'bot' + str(c_)} in {v_.get('name')} (a man {'hurt' if wound else 'lost'} in its arc)", at=(x, z))
        try: perc._report(tv_, c_, now_, "loss")
        except Exception: ctx.inc("splash_report_exc")
def _splash_hurt(i_, old_, cur_):   # s8t327 review: health.py calls this when a soldier's hp read drops by SPLASH_WOUND_HP or more (still alive)
    b_ = ctx.bots.get(i_)
    if b_ is None or b_.get("kind") != 2 or b_.get("x") is None or old_ - cur_ < _SPLASH_WOUND_HP or cur_ <= 0.0: return
    _splash_loss(hits.team.get(i_), b_["x"], b_["z"], time.time(), wound=True)
if SPLASH_ON: ctx.splash = splash; hits.splash_fn = _splash_hit; health.drop_fn = _splash_hurt
crew.weapons = weapons   # v59z118: AT soldiers by the weapon data (crew.is_at_soldier)
engineer.crew = crew   # v59z26: own planner paths for the mine-spot check
crew.eng = engineer if ENG_ON else None   # v59z109: a tank's engineer driver repairs his own tank (crew.selfrep_step)
if getattr(crew, "naval", None) is not None: crew.naval.gunner = gunner   # s8t55: craft gunners (plane rear guns, landing-craft MGs) are aimed by the gunner   # v59j: AA projectile speed from the seat weapons of the vehicle
BREACH_ON = _flag("breach", True)   # v59z198 (USER 2026-11-28 Omaha Charlie: 'Allied Bots need to know how to do this' - Bangalore door breaching): brainlib/breach.py
breach = None
if BREACH_ON:
    try:
        from brainlib.breach import Breach
        breach = Breach(ctx, NAV, items, veh, hits, health, mover, _fm, crew, perc, HERE, nav3d_mod.PRE or LEVEL, rounds=rounds, dodge=dodge)   # v59z199: charges from rounds, dodge from them
    except Exception as e_:
        import traceback as _tb_br; ctx.log(f"BREACH failed {e_!r} " + _tb_br.format_exc().replace(chr(10), ' | ')[-600:]); breach = None
if breach is not None and getattr(nav3d, "pg", None) is not None and hasattr(breach, "n3_sync"):   # s8t459 DOORBLD / LEARNSEAL (rules at brainlib/nav3d.py DOORBLD_ON)
    try:
        _n3d_ = breach.n3_sync(nav3d); _n3u_ = nav3d.unseal(log=ctx.log, why="doors at the start")
        if _n3d_ or _n3u_: ctx.log(f"DOORBLD {len(breach.doors)} standing doors shut {_n3d_} building-map links; LEARNSEAL at the start: {_n3u_} learned blocks / narrow passages opened")
    except Exception as e_: ctx.log(f"DOORBLD start failed {e_!r}")
from brainlib.spawnsel import SpawnSel
# v59z219 POCKET (USER 2026-12-01 Mimoyecques pic 1, facts at brainlib/pocket.py): men on ground that leads nowhere on foot get out by the water
POCKET_ON = _flag("pocket", True)   # switch pocket.txt '0' = off
pocket = None
if POCKET_ON and NAV is not None:
    try:
        from brainlib.pocket import Pocket
        pocket = Pocket(ctx, NAV, crew, mover, perc, lambda i_: hits.team.get(i_), lambda: cps.owner, lambda: CAPTURABLE)
    except Exception as e_:
        ctx.log(f"POCKET failed {e_!r}"); pocket = None
ctx.pocket = pocket
spawnsel = SpawnSel(ctx, health, crew, cps, NAV)   # v59r: brain-chosen spawn group / point (DLL v103zf), every map
import brainlib.naval as _navmod0; _navmod0.GUNSAFE_ON = _flag("shipguns", True)   # v59z84 (USER s8t156): ships take stations outside the coastal guns' arcs / behind terrain
SUB_ON = _flag("subs", True)   # v59z60 (USER 2026-11-10: subs in co-op + 'a sub controller'): brainlib/sub.py - spawn jobs, depth planes, torpedoes
if SUB_ON and getattr(crew, "naval", None) is not None:
    try:
        from brainlib.sub import Sub; crew.naval.sub = Sub(ctx, crew.naval, crew, HERE, LEVEL_INFO)
    except Exception as e_: ctx.log(f"SUB init failed {e_!r} - subs keep no brain controller")
elif not SUB_ON: ctx.log("SUB module off (switch subs = 0) - subs keep no brain controller")
shipresv = None   # v59z230 / s8t330 (USER 2026-12-02 FH Iwo Jima: 'Only bots who are going to use the carrier/use the planes on the carrier should spawn on the carrier'): brainlib/shipresv.py
if _flag("shipresv", True) and getattr(crew, "naval", None) is not None:
    try:
        from brainlib.shipresv import ShipResv
        _sb = getattr(crew.naval, "sub", None)
        shipresv = ShipResv(ctx, crew.naval, crew, HERE, LEVEL_INFO, (_sb.ot, _sb.lv) if (_sb is not None and getattr(_sb, "ot", None)) else None)
    except Exception as e_: ctx.log(f"SHIPRESV init failed {e_!r} - ship spawns as before"); ctx.__dict__["pilot_groups"] = set()
else: ctx.__dict__["pilot_groups"] = set()
kitsel = None   # v59z43 (USER 2026-11-08): situational kit choice at the spawn (DLL v103zu 'kits' / 'kitpref'); switch kitsel.txt
if _flag("kitsel", True):
    from brainlib.kitsel import KitSel; kitsel = KitSel(ctx, health, crew, items, hits)
    kitsel.perc = perc   # s8t490 KITRANGE
    kitsel.weapons = weapons   # v59z111: item roles take 'anti-armour' from the mod's weapon data
    kitsel.guard = _flag("kitguard", True)   # v59z111: DLL v104n KITGUARD (a restricted kit at a spawn without a fresh brain preference is replaced)
    ctx.kitsel = kitsel   # v59z112: crew.py / air.py ask which kit a bot has (boarding weights, parachute)
from brainlib.ladders import LandLadders
lladders = LandLadders(ctx, os.path.join(HERE, "Maps", LEVEL_INFO["key"]) if LEVEL_INFO.get("key") else None)   # v59r: land ladders (Maps/<key>/ladders.json)
def _obj_xz(i_):   # v53w: the CP the bot's last OBJ plan walked to (x, z) for fight.open_move
    cp_ = ctx.__dict__.get("last_obj", {}).get(i_); c_ = NAV.cps.get(cp_) if (NAV is not None and cp_) else None
    return (c_[0], c_[1]) if c_ else None
fighter.obj_xz = _obj_xz
def _obj_info(i_):   # v53x: objective state + the bot's risk for fight.push_or_cover
    cp_ = ctx.__dict__.get("last_obj", {}).get(i_); c_ = NAV.cps.get(cp_) if (NAV is not None and cp_) else None; b_ = ctx.bots.get(i_)
    if not c_ or not b_: return None
    t_ = hits.team.get(i_); now_ = time.time(); en_ = []
    for e_, m_ in (perc.mem.get(t_) or {}).items():
        if isinstance(e_, tuple) or now_ - m_[3] > 8.0: continue
        o_ = perc._obj(e_); en_.append((o_["x"], o_["z"]) if o_ else (m_[0], m_[2]))
    r_ = (c_[2] if len(c_) > 2 else 15.0) + 15.0
    h_ = health.hp.get(i_); low_ = bool(h_ and h_[1] > 0 and h_[0] / h_[1] < 0.5)
    return dict(cp=cp_, dist=math.hypot(c_[0] - b_["x"], c_[1] - b_["z"]), ours=cps.owner.get(cp_) == t_,
                enemies_on=sum(1 for ex_, ez_ in en_ if math.hypot(ex_ - c_[0], ez_ - c_[1]) < r_),
                risk=sum(1 for ex_, ez_ in en_ if math.hypot(ex_ - b_["x"], ez_ - b_["z"]) < 60.0) + (2 if low_ else 0))
fighter.obj_info = _obj_info
perc.prio_fn = crew.at_near_vehicle   # v53k: infantry shoots enemy AT soldiers near friendly vehicles first
def _shooter_reach(i_, b_, o_, sk_):
    """s8t367 hitswitch (perception.HITPICK_ON): the shooter sk_ (body o_) is on foot and within the reach of a firearm bot i_ carries"""
    if VEH_ON and any(sk_ in (v_.get("crew") or []) or sk_ in (v_.get("pcrew") or []) for v_ in veh.v.values() if not (NESTPRIO_ON and mg_nest(v_))): return False   # s8t498 NESTPRIO: the man behind a tripod gun stands in the open
    return fighter.can_engage(i_, dict(x=b_["x"], y=b_["y"], z=b_["z"], t=(o_["x"], o_["y"], o_["z"])))
from brainlib.vehfire import NESTPRIO_ON; from brainlib.vehicles import mg_nest   # s8t498 NESTPRIO (rule in vehfire.py)
perc.reach_fn = _shooter_reach
perc.range_fn = lambda i_, b_, o_: fighter.can_engage(i_, dict(x=b_["x"], y=b_["y"], z=b_["z"], t=(o_["x"], o_["y"], o_["z"])))   # s8t506 PICKREACH (rule in perception.py)
# s8t506 GLIMPSE. FACT [V 164 heals / heal walks / supply walks / repairs ended 'aborted: sees N', audit]: 71 had no fight within 4 s, 41 began the same heal again within 6 s (Bocage bot52: 'target 17 at 230 m is beyond the
# reach', 'HEALGO aborted: sees 17', HEALGO again): the reaction under fire asks since s8t334 whether he can fight the enemy he sees, these did not. RULE [D] (switch glimpse): only an enemy he can fight, or danger, ends them
GLIMPSE_ON = _flag("glimpse", True)
def _glimpse(i, b, now, fights):
    """True: the enemy in sight is out of his reach and no danger - what he is doing goes on"""
    if not GLIMPSE_ON or fights or b.get("tb") is not None or perc.danger(i, b, now, hits): return False
    ctx.inc("glimpse_kept"); return True
ctx.terr = crew.vn   # v53h: terrain heights (Maps/<level>/vnav.bin, verified s7t4 against resting mines) for terrain cover (core.ground_dy / terrain_lip)
if NAV is not None and crew.vn is not None: NAV.wi_hgt = crew.vn.height; NAV.wi_ctx = ctx   # s8t509 WAYIN
ctx.log(f"TERRAIN heights for cover: {'vnav.bin %d x %d cells of %s m' % (crew.vn.w, crew.vn.h, crew.vn.c) if crew.vn is not None else 'none (old behaviour)'}")
import brainlib.perception as _eyesmod; _eyesmod.eyes_fast(_flag("eyesfast", True))   # s8t442 switch eyesfast: bots look for enemies twice as often
navmod.FASTSTART_ON = _flag("faststart", True)   # s8t442 switch faststart
if SECOND is not None: SECOND.attach(crew.vn if VEH_ON else None, NAV)   # s8t442: the helpers get this map (no map: they end)
def _crewm(d):   # v53: input mask of a crew bot at mount (bits 0 steer / 3 throttle / 4 / 5 look / 8 fire / 23 coax)
    p_ = d.split()
    try: m_ = int.from_bytes(bytes.fromhex(p_[3])[:4], "little"); ctx.log(f"CREWMASK {p_[1]} mask {m_:#010x} bit0 {m_ & 1} bit3 {(m_ >> 3) & 1} bit4 {(m_ >> 4) & 1} bit5 {(m_ >> 5) & 1} bit8 {(m_ >> 8) & 1} bit23 {(m_ >> 23) & 1}")
    except (IndexError, ValueError): ctx.log("CREWMASK " + d.strip())
ctx.on("peek Zm", _crewm)
crew.vwake_on = _flag("vwake", True)   # v53b: wake the driven vehicle's rigid bodies while it is told to move (DLL v102i 'vwake'); vwake.txt '0' = off
def _vprobe(d):   # v53b: VPROBE (input slots / ext / ctlx / rigid bodies + sleep) every 1 s per driver; vwake replies counted, first 20 logged
    if d.startswith("vwake"):
        ctx.inc("crew_vwake_reply"); (ctx.log("VWAKE " + d.strip()) if ctx.stats["crew_vwake_reply"] <= 20 else None); return
    ctx.inc("crew_vprobe"); (ctx.log("VPROBE " + d.strip()) if ctx.stats["crew_vprobe"] <= 300 else None)
ctx.on("vprobe ", _vprobe); ctx.on("vwake ", _vprobe)
gren.veh = veh; gren.perc = perc; gren.health = health; gren.weapons = weapons   # v59z130: grenades per life from weapons _items
heal_seek = {}
from brainlib import supply as supply_mod
from brainlib.supply import Supply, SUP_WAIT_S, SUP_MAX_S, SUP_COOL_S
SUPPLY_ON = _flag("supply", True)   # v53w (USER 2026-11-01): soldiers resupply health / ammo at the map's depots; supply.txt '0' = off
supply = Supply(ctx, health, hits, veh, perc)
if getattr(crew, "vn", None) is not None: supply.ground = lambda x_, z_: crew.vn.height(x_, z_)   # s8t444 SUPUP: the ground under a depot (vehicle-map terrain)
def _sup_bnode(x_, y_, z_):
    """s8t444 SUPUP: the building-map node at a depot on a raised floor that a man can get to from the street, or None (defined before
    _gun_bnode / _bnode_live: looked up when called)"""
    nd_ = _gun_bnode(x_, y_, z_)
    return nd_ if nd_ is not None and _bnode_live(nd_) else None
supply.bnode = _sup_bnode
supply_check = {}
# s8t332 (USER FH Foy 21:42: 'Bots did not seem to pick up any of the weapons pre-spawned on the map'): brainlib/kitpick.py - an idle bot takes a better kit
# lying near it (plan KITGO); switch kitpick (0 = off)
KITPICK_ON = _flag("kitpick", True); kitpick = None
if KITPICK_ON and kitsel is not None:
    try:
        from brainlib.kitpick import KitPick; kitpick = KitPick(ctx, kitsel, items, weapons, veh, perc, hits, mover, engineer.walk)
        try:   # s8t337 (trapuse): kits the trap audit found out of a body's reach (a cart bed) - not walked to
            from brainlib.trapuse import shut_kits as _sk37; kitpick.shut_kits = _sk37(TRAPS) if TRAPS and _flag("trapshut", False) else []
        except Exception: kitpick.shut_kits = []
    except Exception as e_: kitpick = None; ctx.log(f"KITPICK module not loaded {e_!r}")
stuckaudit = None   # s8t337 (rules at brainlib/stuckaudit.py): the stuck ledger with self-checked remedies (switches stuckaudit, selffix)
if NAV is not None and _flag("stuckaudit", True):
    try:
        from brainlib.stuckaudit import Ledger as _Ledger37
        stuckaudit = _Ledger37(ctx, os.path.dirname(NAV.path), nav=NAV, traps=TRAPS, mover=mover, gunuse=gunuse, kitpick=kitpick, fix=_flag("selffix", True))
        stuckaudit.nav3d = nav3d; ctx.nav3d = nav3d; stuckaudit.apply(); ctx.stuckaudit = stuckaudit   # s8t509: avoid3d
    except Exception as e_: stuckaudit = None; ctx.log(f"SELFAUDIT start failed {e_!r}")
watchdog = None; assume = None   # s8t479 (rules at brainlib/watchdog.py / brainlib/assume.py): the progress watchdog (switches wdog, wdogfix) and the live assumption checks (switch assume)
if _flag("wdog", True):
    try:
        from brainlib.watchdog import Watchdog as _WD79
        watchdog = _WD79(ctx, crew=crew, gunuse=gunuse, here=HERE, level_dir=os.path.dirname(NAV.path) if NAV is not None else _LVL39, fix=_flag("wdogfix", False))
    except Exception as e_: watchdog = None; ctx.log(f"WDOG start failed {e_!r}")
if _flag("assume", True):
    try:
        from brainlib.assume import Assume as _AS79; assume = _AS79(ctx, crew=crew)
    except Exception as e_: assume = None; ctx.log(f"ASSUME start failed {e_!r}")
# s8t339 (USER 2026-12-04 'Lets do 1,2,3,4,6,7' + the vehicle / emplacement learner): the failure ledger (brainlib/failaudit.py, switch failaudit),
# the game's limits (brainlib/limits.py, switch learnlimits), the vehicle learner (brainlib/vehlearn.py, switches vehlearn / vrolefill / vgunmulti /
# vtrial); their report sections go into audit_report.txt (stuckaudit _report); unresolved items -> the report bundle (brainlib/bundle.py, switch bundle)
ctx.audit_sections = []; failaudit = None; limits39 = None; vlearn = None; bundle39 = None
if ASSETS is not None: ctx.audit_sections.append(ASSETS.report)   # s8t344: idle guns / unusable vehicles of the map build's asset audit
if _LVL39 and os.path.isdir(_LVL39) and _flag("failaudit", True):
    try:
        from brainlib.failaudit import FailAudit as _FA39
        failaudit = _FA39(ctx, _LVL39, fix=_flag("selffix", True), perc=perc, gunner=gunner, hits=hits, log=ctx.log); ctx.audit_sections.append(failaudit.report)
        if gunuse is not None: gunuse.fa = failaudit; gunuse.listeners.append(failaudit.on_gun)
        if kitpick is not None: kitpick.fa = failaudit; kitpick.listeners.append(failaudit.on_kit)
    except Exception as e_: failaudit = None; ctx.log(f"FAILAUDIT start failed {e_!r}")
ctx.modname = LEVEL_INFO.get("mod") or "bf1942"   # s8t423 HELICALL: the mod (brainlib/heli.py call_mod: EoD / DC)
if _flag("learnlimits", True):
    try:
        from brainlib.limits import Limits as _Lim39
        limits39 = _Lim39(ctx, HERE, LEVEL_INFO.get("mod") or "bf1942", log=ctx.log); ctx.audit_sections.append(limits39.report)
        if gunuse is not None: gunuse.limits = limits39
        if kitpick is not None: kitpick.limits = limits39
    except Exception as e_: limits39 = None; ctx.log(f"LIMITS start failed {e_!r}")
if _flag("vehlearn", True) and gunuse is not None:
    try:
        from brainlib.vehlearn import VehLearn as _VL39
        vlearn = _VL39(ctx, _LVL39 if (_LVL39 and os.path.isdir(_LVL39)) else None, LEVEL_INFO.get("mod") or "bf1942", crew.veh, crew, gunner, gunuse, hits, controlled=ab.controlled,
                       fill=_flag("vrolefill", True), multi=_flag("vgunmulti", True), trial=_flag("vtrial", True), log=ctx.log)
        gunuse.vlearn = vlearn; gunuse.listeners.append(vlearn.on_gun); crew.vlearn = vlearn; ctx.audit_sections.append(vlearn.report)
        vlearn.judge_ok = lambda: getattr(ab, "mode", "both") == "both"   # second review s8t339: A/B rounds (one brain team) are not counted
    except Exception as e_: vlearn = None; ctx.log(f"VEHLEARN start failed {e_!r}")
deathwhy = None   # s8t509 DEATHWHY (rules at brainlib/deathwhy.py)
try:
    from brainlib import deathwhy as _dw509
    if _dw509.ON: deathwhy = ctx.deathwhy = _dw509.DeathWhy(ctx, _LVL39, hits=hits, crew=crew, weapons=weapons, gunner=gunner, cps=getattr(crew, "cps", None), nav=NAV); ctx.audit_sections.append(deathwhy.report)
except Exception as e_: deathwhy = None; ctx.log(f"DEATHWHY start failed {e_!r}")
vaudit = None   # s8t453 VEHICLE USE REPORT (brainlib/vehaudit.py, switch vehaudit): per vehicle type and team, crewed / moving / parked / empty and why, spawns men
if _flag("vehaudit", True):   # did not leave, ship-deck waits -> a section of audit_report.txt + Maps/<map>/vehaudit.json (observation only)
    try:
        from brainlib.vehaudit import VehAudit as _VA453
        vaudit = _VA453(ctx, _LVL39 if (_LVL39 and os.path.isdir(_LVL39)) else None, crew, controlled=ab.controlled, log=ctx.log)
        ctx.vehaudit = vaudit; ctx.audit_sections.append(vaudit.report)
    except Exception as e_: vaudit = None; ctx.log(f"VEHAUDIT start failed {e_!r}")
if swtrial39 is not None: ctx.audit_sections.append(swtrial39.report)
if _LVL39 and _flag("bundle", True):
    try:
        from brainlib.bundle import Bundle as _Bd39; bundle39 = _Bd39(ctx, HERE, _LVL39, LEVEL_INFO.get("key"), log=ctx.log)
        if failaudit is not None: bundle39.add("failure ledger", failaudit.unresolved)
        if stuckaudit is not None: bundle39.add("stuck ledger", stuckaudit.unresolved)
        if vaudit is not None: bundle39.add("vehicle use", vaudit.unresolved)   # s8t453
        if vlearn is not None: bundle39.add("vehicle learner", lambda: [f"{k}: switched OFF on this map ({r['off'].get('score')} credits/bot-min)" for k, r in vlearn.d["t"].items() if r.get("off")], info=True)
    except Exception as e_: bundle39 = None; ctx.log(f"BUNDLE start failed {e_!r}")
breaker39 = None   # s8t339 (brainlib/breaker.py, switch breaker): created before the main loop, once every subsystem exists
def _audit_alone39():
    """s8t339: no stuck ledger (switch stuckaudit 0) -> audit_report.txt holds the other ledgers' sections alone"""
    if not _LVL39 or not ctx.audit_sections: return
    L = [f"BF42AI self-audit report - {LEVEL_INFO.get('key')} - {time.strftime('%Y-%m-%d %H:%M')} (stuck ledger off: switch stuckaudit 0)"]
    for fn_ in ctx.audit_sections:
        try: L += [""] + [str(x) for x in (fn_() or [])]
        except Exception as e_: L += ["", f"(a report section failed: {e_!r})"]
    try:
        p_ = os.path.join(_LVL39, "audit_report.txt"); open(p_ + ".tmp", "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n"); os.replace(p_ + ".tmp", p_)
    except OSError: pass
def _round_close39(now, why="round"):
    """s8t339: a round's end (or the stop) closes every ledger in order - the learners first, then the stuck ledger (its report carries their sections),
    the switch trials (the stuck totals of this round), the report bundle"""
    for nm_, ob_, fn_ in (("VEHLEARN", vlearn, lambda: vlearn.round_end(now, why)), ("VEHAUDIT", vaudit, lambda: vaudit.round_end(now, why)), ("FAILAUDIT", failaudit, lambda: failaudit.round_end(now, why)), ("LIMITS", limits39, lambda: limits39.save()), ("GUNTRAP", guntrap, lambda: guntrap.round_end()), ("DEATHWHY", deathwhy, lambda: deathwhy.round_end(now, why)), ("DRIVESCORE", getattr(crew, "dmem", None), lambda: crew.dmem.round_end(now, why))):
        if ob_ is None: continue
        try: fn_()
        except Exception as e_: ctx.inc("ledger39_exc"); ctx.log(f"{nm_} {why} end failed {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
    try:   # s8t470 TURNLEARN: the plane turns learned this round saved; the player's turns studied from this round's replay (brainlib/turnlearn.py)
        tl_ = getattr(getattr(getattr(crew, "naval", None), "air", None), "tlearn", None)
        if tl_ is not None: tl_.round_end(now, why)
    except Exception as e_: ctx.inc("ledger39_exc"); ctx.log(f"TURNLEARN {why} end failed {e_!r}")
    for nm_, ob_ in (("WDOG", watchdog), ("ASSUME", assume), ("LEASE", lease)):   # s8t479: the watchdog's WDOGSUM / DATASTALE and the ASSUMESUM lines of this round
        if ob_ is None: continue
        try: ob_.round_end(now, why)
        except Exception as e_: ctx.inc("ledger39_exc"); ctx.log(f"{nm_} {why} end failed {e_!r}")
    try:   # s8t508 BOMBLEARN: the bombers' audit of this round
        bl_ = ctx.__dict__.get("bomb_learner"); bl_ is None or bl_.audit(time.time(), final=True)
    except Exception as e_: ctx.inc("bomblearn_exc"); ctx.log(f"BOMBAUDIT {why} end failed {e_!r}")
    if stuckaudit is not None:
        try: stuckaudit.round_end(now, why=why)
        except Exception as e_: ctx.inc("selfaudit_exc"); ctx.log(f"SELFAUDIT {why} end failed {e_!r}")
        if swtrial39 is not None and getattr(stuckaudit, "last_round", None):
            try: swtrial39.round_end(*stuckaudit.last_round)
            except Exception as e_: ctx.log(f"SWTRIAL round end failed {e_!r}")
            stuckaudit.last_round = None
    else: _audit_alone39()
    if bundle39 is not None:
        try: bundle39.maybe(now, why)
        except Exception as e_: ctx.log(f"BUNDLE failed {e_!r}")
_RC39 = {"rn": None}
def _rc39_reset(now_, last_, start_):
    """review s8t339: the round close runs FIRST in the tickets reset hooks - before the round summary (roundsum.round_end) rotates bf42brain.log
    into logs/ and re-bases ctx.rn(), so the ledgers read this round's counters and the bundle zips this round's log; the main loop's round check
    (roundsum.n) is then skipped once"""
    _RC39["hooked"] = True; _round_close39(time.time(), "round")
if tickets is not None: tickets.on_reset.insert(0, _rc39_reset)
freeze = None; ctx.frozen = False   # s8t338 (rules at brainlib/freeze.py): the world-freeze guard - a pause / the quit is no stuck (switch freezeguard)
if _flag("freezeguard", True):
    try:
        from brainlib.freeze import Freeze as _Freeze38; freeze = _Freeze38(ctx, log=ctx.log)
    except Exception as e_: freeze = None; ctx.log(f"FREEZE guard not loaded {e_!r}")
def kitgo_step(i, b, pl, now):
    r_ = kitpick.step(i, b, pl, now) if kitpick is not None else (False, "no kit module")
    if r_ is None: return
    if kitpick is not None: kitpick.end(i, pl, now, r_[0], r_[1])
    release(i); ctx.plan.pop(i, None)
def supply_step(i, b, pl, now):
    """v53w: walk to the depot, stand inside its radius until refilled (game: workOnSoldiers) or SUP_WAIT_S, trip limit SUP_MAX_S"""
    def end(why, k):
        if pl.get("b3") is not None:   # s8t444 SUPUP: the building-map walk ends with the trip
            pl.pop("bw", None)
            try: nav3d.leave(i, now, "supply")
            except Exception: pass
        ctx.inc(f"supply_end_{k}"); ctx.log(f"SUPPLY end bot{i} {pl['kind']}: {why} after {now - pl['t0']:.1f} s"); supply.cool[i] = now + SUP_COOL_S; release(i); ctx.plan.pop(i, None)
    if supply.done(i, b, pl["kind"]): return end("refilled", "ok")
    if now - pl["t0"] > SUP_MAX_S: return end("time limit", "time")
    c_ = pl.get("c") or pl["goal"]   # s8t368 SUPPLYSNAP (rule at brainlib/supply.py SUP_SNAP_ON): arrival is measured from the depot centre, the walk goes to pl['goal']
    d = math.hypot(c_[0] - b["x"], c_[1] - b["z"])
    b3_ = pl.get("b3")   # s8t444 SUPUP (rule at brainlib/supply.py SUP_UP_ON): a depot on a raised floor - walked to on the building map (ladders / stairs)
    if b3_ is not None and not pl.get("b3done"):
        r3_ = bwalk(i, b, pl, now, b3_)
        if r3_ == "FAIL": supply.bad_note(pl, now); return end("no building-map way up to the raised floor", "upfail")
        if r3_ != "DONE": return
        pl["b3done"] = now; pl.pop("bw", None); ctx.inc("supply_up_reached")
        try: nav3d.leave(i, now, "supply up")
        except Exception: pass
    if (b3_ is not None and pl.get("b3done")) or d <= max(0.8, pl["r"] - 0.6):   # (up there: the node nearest the depot is the spot)
        if pl["tin"] is None: pl["tin"] = now; ctx.inc("supply_reached"); ctx.set_pose(i, "crouch")
        if pl["kind"] == "ammo" and supply_mod.SUP_DRY_ON:   # s8t496 SUPDRY (rule at brainlib/supply.py)
            why_ = supply.comes(i, b, pl, now)
            if why_: return end(why_, "wait")
        elif now - pl["tin"] > SUP_WAIT_S: return end("not refilled inside the radius", "wait")
        ctx.send(f"ctl {i} 0 0 300 0 0"); return
    r = engineer.walk(i, b, pl, (round(pl["goal"][0], 1), round(pl["goal"][1], 1)), now)
    if r == "nopath": supply.bad_note(pl, now); end("no path", "nopath")
    elif r == "arrived" and pl.get("c") is not None:   # s8t368 SUPPLYSNAP: walk() stops WALK_WP_M short - the last metre straight to the open cell inside the radius
        pl["target"] = pl["goal"]; pl["wp2d_pts"] = [pl["goal"]]; engineer.mover.step(i, b, pl, now); ctx.inc("supply_goal_last")
UF_CLOSE_M = 25.0   # [D] v59z98: a threat this near -> stand at the cover spot (see underfire_step)
UF_COVER_WAIT_S = 1.5   # [D] v59z93: longest wait for the ray cover search before the heightmap search is used
UF_MAX_S, UF_CALM_S, UF_COOL_S = 8.0, 2.5, 4.0   # v53x [D]: under-fire reaction at most 8 s; ends 2.5 s after the last danger signal; cooldown
# s8t334 TO THE WOOD UNDER FIRE (USER FH Foy 2026-12-03: 'advancing in the open and not utilizing cover whilst advancing/concealment (i.e. the forrests
# on both sides of the road)'). FACTS [V r334 analysis B]: 658 of 1368 under-fire reactions found no cover in reach and zig-zagged on toward the
# objective in the shooter's sight; the user's late long-range victims died 8-45 m from a wood. NOW (lethal mods, switch 'ufconceal'): no cover in
# reach and the threat farther than UF_CONCEAL_MIN_M -> the nearest wood cell within UF_CONCEAL_R (brainlib/conceal.py: not toward the threat,
# straight walking line) is the cover spot (crouch there, face the threat - the cover branch); the walk there is not ended by calm, the reaction
# lasts up to UF_CONCEAL_MAX_S. A bot already in a wood stays there. [D]
UF_CONCEAL_MIN_M, UF_CONCEAL_R, UF_CONCEAL_MAX_S = 60.0, 60.0, 20.0
UF_CONCEAL_EXP = 1500   # [D] s8t334: A* expansions for a wood behind a hedge / fence (one try per reaction; nav.astar_xz, ~60 m of path)
# s8t335 'HERE' NEEDS A NEAR BLOCKER (FACTS [V r335 analysis B]: underfire_cover_here was 59-71 % of the under-fire starts in r1-r6 vs 39 % the round
# before; 24 of the 25 logged spots were '0 m away' in open ground, the threat 170-300 m out, 8 of them ended at the 8 s time limit with the fire still
# coming; the rule took an eye line blocked ANYWHERE along it - a hedge by the shooter, a body - which core.cover_hit does not call cover). NOW [D]: in a
# lethal mod, against a threat beyond UF_CONCEAL_MIN_M, with the bot not in a wood, 'here' is taken only when the eye line is blocked near the bot
# (core.cover_hit: an object within COVER_NEAR_M, terrain within TERRAIN_NEAR_M, no body); else the terrain / wood / zig-zag path of a reaction without
# cover (underfire_here_near / _far / _refused). Switch 'ufherenear'.
# s8t335 THE WOOD WALK GOES ON PAST A FAR ENEMY (FACT [V r335 analysis B]: 22 of the 40 r1 wood walks ended 'aborted: sees X' within 0-2 s, 8 of 20 traced
# became a far fight in place in the open at 124-300 m - bot51 at 207 m with its wood 55 m away): a walk to a wood (pl['cf']) is not ended by an enemy in
# sight beyond fight.FAR_INPLACE_M while no new hit came since it began (uf_wood_keep_far); a nearer enemy or a hit ends it as before. Switch 'ufwoodkeep'.
UF_HERE_NEAR = LETHAL_LONG and _flag("ufherenear", True)
UF_WOOD_KEEP = _flag("ufwoodkeep", True)
def _uf_here_far(i, b, th_):
    """s8t335: True when the under-fire 'here' must not be taken (rule at UF_HERE_NEAR)"""
    e_ = (ctx.__dict__.get("uf_eye") or {}).get(i)
    if e_ is None or e_[2] is None or abs(e_[0] - th_[0]) > 1.0 or abs(e_[1] - th_[2]) > 1.0: ctx.inc("underfire_here_noeye"); return False
    near_ = _core34.cover_hit(e_[2]); ctx.inc("underfire_here_near" if near_ else "underfire_here_far")
    if near_ or not UF_HERE_NEAR: return False
    if math.hypot(th_[0] - b["x"], th_[2] - b["z"]) <= UF_CONCEAL_MIN_M or (CONCEAL is not None and CONCEAL.wood(b["x"], b["z"])): return False
    ctx.inc("underfire_here_refused")
    if ctx.rn("underfire_here_refused") <= 30: ctx.log(f"UNDERFIRE bot{i} at ({b['x']:.0f},{b['z']:.0f}): eye line to the threat at ({th_[0]:.0f},{th_[2]:.0f}) blocked {e_[2][1]:.0f} m out only - not cover, looks on")
    return True
def _uf_wood_keep(i, b, pl, now, sv_h):
    """s8t335: True while a walk to a wood goes on past the enemy in sight (rule at UF_WOOD_KEEP)"""
    if not UF_WOOD_KEEP or pl.get("state") != "UNDERFIRE" or pl.get("uf_urg") or pl.get("cf") is None or pl.get("cg") is None or fight_mod.FAR_INPLACE_M is None or not sv_h: return False
    if math.hypot(pl["cg"][0] - b["x"], pl["cg"][1] - b["z"]) <= 1.0: return False
    lh_ = hits.foot_hit(i)
    if lh_ and lh_[0] > pl["cf"]: return False
    o_ = perc._obj(sv_h[0])
    if not o_ or o_.get("x") is None or math.hypot(o_["x"] - b["x"], o_["z"] - b["z"]) <= fight_mod.FAR_INPLACE_M: return False
    ctx.inc("uf_wood_keep_far"); return True
uf_check, uf_cool = {}, {}
AIR_RAID_M, AIR_RAID_H = 120.0, 200.0   # v59z45 (USER s8t85: Allies 'mostly stood around getting shot'; FACT [V log]: 170 of 320 UNDERFIRE starts were 'air raid' - every plane
AIR_RAID_LOW_H, AIR_RAID_DIVE_VY = 60.0, -4.0   # passing within 160 m / 300 m up froze the infantry): only a plane low (< 60 m up) or diving (vy < -4 m/s), 120 m / 200 m [D]
# [D] s8t51 (was 160 m / 300 m): an enemy plane within this ground distance and this height above a soldier, flying toward it
PLANE_VTS_AIR = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber")
# v59z117 (USER 2026-11-17: 'Can you make it so bot infantry ignore flying planes? I know we added them being aware of planes, but I think it
# hurts gameplay'). FACTS [V logs, the two full Forgotten Hope rounds]: 100 of 298 and 118 of 414 UNDERFIRE starts were 'air raid'. NOW (switch
# inf_air, default 0): no air-raid cover reaction, and a hit whose shooter sits in a plane starts no reaction of a soldier on foot (hits.foot_hit).
# Unchanged: infantry never shoots at planes (s8t51), AA / MG gun crews and vehicle gunners still fight planes, pilots fly as before.
INF_AIR = _flag("inf_air", False)
import brainlib.hits as _hitsmod; _hitsmod.INF_IGNORE_AIR = not INF_AIR
hits.human_air_fn = lambda: VEH_ON and any("H" in (v_.get("crew") or []) and v_.get("vtype") in PLANE_VTS_AIR for v_ in veh.v.values())
# v59z143 NO PLANES AS SOLDIERS (rule and facts at perception._air): the crews of planes (live vehicle list, every 0.25 s) and positions at a plane
# are not soldiers for perception / target choice; a native threat (the game AI's own pick) within NATIVE_AIR_M of a plane, or more than
# NATIVE_AIR_H above the terrain there (heightmap), is no infantry target either [D]
NATIVE_AIR_M, NATIVE_AIR_H = 15.0, 30.0
# s8t444 HELIINF (USER 2026-12-14 Charlie Don't Surf: 'Have infantry use their weapons against helicopters. Prioritize the highest threat targeting wise
# (i.e. infantry or vehicles in your sight or about to be would be a higher threat most of the time), but other times shooting at a helicopter may be the
# correct move. You can see how I dropped a heli with my rifle by shooting out the pilot in the round'). FACTS [V code]: since v59z143 every man in a
# VTFighter / VTDiveBomber / VTBomber / VTLevelBomber - EoD's helicopters are VTBomber / VTFighter - is no soldier for perception (USER 2026-11-20 FH Fall
# Weiss: infantry should not shoot at planes). RULE [D] (switch heliinf): the PILOT of a helicopter (vehphys 'heli') HELIINF_H or less over the ground is a
# soldier again for perception (seen, heard, a target); higher helicopters, every plane and the other men aboard stay out. His sight / fire rays end
# HELI_RAY_SHORT_M before him (the hull would stop them), the aim goes to his seat (DLL seat point, fight.aim), and pick() ranks him HELI_PRIO_M farther than
# he is unless the helicopter is a threat now: it shot this man, or it hovers / lands within HELI_NEAR_M (perception.pick). Counters perc_heli_*.
HELIINF_ON = _flag("heliinf", True); HELIINF_H = 60.0
_air_c = {"t": -1.0, "s": frozenset(), "p": (), "hp": {}}
def _heli_v(v_):
    try: return bool((crew.data(v_).get("phys") or {}).get("heli"))
    except Exception: return False
def _air_cache():
    tn_ = time.time()
    if tn_ - _air_c["t"] > 0.25:
        s_, p_, hp_ = set(), [], {}
        if VEH_ON:
            for v_ in list(veh.v.values()):
                if v_.get("vtype") in PLANE_VTS_AIR and veh.alive(v_):
                    cr_ = list(v_.get("crew") or []) + list(v_.get("pcrew") or [])   # s8t347: + other human players flying it (DLL v105s 'pc')
                    if HELIINF_ON and v_.get("y") is not None and _heli_v(v_):   # s8t444 HELIINF: a low helicopter's pilot is a soldier
                        T_ = getattr(ctx, "terr", None); g_ = None
                        try: g_ = T_.h_in(v_["x"], v_["z"]) if T_ is not None else None
                        except Exception: g_ = None
                        dr_ = crew.driver_of(v_)   # (a bot pilot; a human pilot's seat is not known here - he stays out)
                        if g_ is not None and dr_ is not None and v_["y"] - g_ <= HELIINF_H:
                            hp_[dr_] = (v_["root"], v_["y"] - g_, v_.get("speed") or 0.0, v_.get("name")); cr_ = [c_ for c_ in cr_ if c_ != dr_]; ctx.inc("perc_heli_pilots")
                    s_.update(cr_)
                    if v_.get("y") is not None: p_.append((v_["x"], v_["y"], v_["z"]))
        _air_c.update(t=tn_, s=frozenset(s_), p=tuple(p_), hp=hp_)
    return _air_c
def _air_at(x, y, z):
    for px_, py_, pz_ in _air_cache()["p"]:
        if (px_ - x) ** 2 + (py_ - y) ** 2 + (pz_ - z) ** 2 <= NATIVE_AIR_M ** 2: return True
    T_ = getattr(ctx, "terr", None)
    if T_ is not None:
        try:
            h_ = T_.h_in(x, z)
            if h_ is not None and y - h_ > NATIVE_AIR_H: return True
        except Exception: pass
    return False
perc.air_fn = lambda e: e in _air_cache()["s"]; perc.air_at = _air_at
perc.heli_fn = lambda e: _air_cache()["hp"].get(e)   # s8t444 HELIINF -> (root, height over the ground, speed, name) of a low helicopter's pilot, else None
def air_danger(i, b, now):
    """s8t51 (USER s8t50: infantry should mostly ignore planes 'unless they're about to bomb said infantry - they should find cover ideally
    before the bomb drops'): an enemy plane (crew team known) 15-300 m above the bot, within 160 m on the ground and closing -> (reason, its
    position) for the UNDERFIRE cover reaction; None otherwise. A plane that close and loud is noticed without line of sight [D]."""
    if not INF_AIR: return None   # v59z117
    t = hits.team.get(i)
    if t not in (1, 2): return None
    for v in veh.v.values():
        if v.get("vtype") not in PLANE_VTS_AIR or v.get("y") is None or not veh.alive(v): continue
        vt = veh.vteam(v)
        if vt not in (1, 2) or vt == t: continue
        dh = v["y"] - b["y"]
        if not 15.0 < dh < AIR_RAID_H: continue
        dx, dz = b["x"] - v["x"], b["z"] - v["z"]; d = math.hypot(dx, dz)
        if d > AIR_RAID_M or v.get("vx", 0.0) * dx + v.get("vz", 0.0) * dz <= 0.0: continue
        if dh > AIR_RAID_LOW_H and v.get("vy", 0.0) > AIR_RAID_DIVE_VY: continue   # v59z45: high and not diving = passing over, ignore
        return (f"air raid: enemy {v['name']} {d:.0f} m out, {dh:.0f} m up, closing", (v["x"], v["y"], v["z"]))
    return None
def _uf_threat(dg_):
    """v53x: the enemy named in a perception.danger reason ('targeted by 12, ...', '12 fires toward us') -> its (x, y, z) or None ('hit' names nobody)"""
    if "human" in dg_:   # v58h: 'hit by the human' / 'human fired nearby' -> the human's position
        from brainlib.perception import HUMAN as _H_; o_ = perc._obj(_H_)
        if o_: return (o_["x"], o_["y"], o_["z"])
        if VEH_ON:   # v59z59: the player in a vehicle (his body position may be unknown there) -> the vehicle
            hv_ = next((v_ for v_ in veh.v.values() if "H" in (v_.get("crew") or [])), None)
            if hv_ is not None: return (hv_["x"], hv_.get("y") or 0.0, hv_["z"])
    for tok in dg_.replace(",", " ").split():
        if tok.isdigit():
            o_ = perc._obj(int(tok))
            if o_: return (o_["x"], o_["y"], o_["z"])
    return None
UFHOLD_ON = _flag("ufhold", True)   # s8t506: rule at 'UFHOLD' below
def underfire_step(i, b, pl, now):
    """v53x (USER 2026-11-01: bots running in the open that take fire must react even when they cannot engage - zig-zag toward the destination,
    take cover, locate the enemy, then engage or keep advancing). Seeing the enemy ends this plan through the main loop's 'enemy in sight ->
    fight' rule (underfire_engage). Threat known: urgent objective (fight.push_or_cover rule) -> zig-zag on; else heightmap cover from the threat
    within 12 m -> go there, crouch and turn toward the threat; no threat position (a plain hit): zig-zag toward the objective."""
    dg_ = perc.danger(i, b, now, hits)
    if not dg_ and pl.get("air"):   # s8t51: an air raid stays 'incoming' while the plane closes
        ad_ = air_danger(i, b, now)
        if ad_: pl["last_dg"] = now; pl["threat"] = ad_[1]
    if dg_:
        pl["last_dg"] = now; th_ = _uf_threat(dg_)
        if th_: pl["threat"] = th_
    hu_ = _td496.haste(ctx, hits.team.get(i)) if (oi_ := _obj_info(i)) and not oi_["ours"] else 0.0   # s8t496 HASTE
    def end(why):
        ctx.log(f"UNDERFIRE end bot{i}: {why} after {now - pl['t0']:.1f} s"); uf_cool[i] = now + UF_COOL_S * (1.0 + 2.0 * hu_); release(i); ctx.plan.pop(i, None)
    th_ = pl.get("threat")
    # v59z91b (USER Market Garden test s8t163: 'Infantry reactions seemed very slow, and multiple infantry sat still while I fired at them').
    # FACTS [V s8t163 log]: brain loop 45 ms (rounds before: 37-42) and the reaction metric 90 ms (22-95 in the 9 Market Garden rounds before)
    # = no tick-rate change; 31 of the player's 67 hits on soldiers met a bot in UNDERFIRE (26 standing), e.g. bot39 'UNDERFIRE ... human fires
    # toward us (2 deg), 28 m' hit 1 s later, bot38 'HUMANNEAR d=14.8 m off=67 deg ... vis=None' hit at 12 m. The under-fire reaction runs to
    # cover / zig-zags with the head where it was: the shooter is only SEEN (-> fight) once the bot happens to face him, or after it has reached
    # cover and turned. NOW [D]: with a known threat position (not an air raid) the bot turns its head to the threat WHILE it moves ('mv' is an
    # omni move, the look is its own command - as the grenade / side-peek moves use it); seeing the shooter ends UNDERFIRE in the main loop.
    def _look_threat():
        if th_ and not pl.get("air"):
            e_ = wrap(math.degrees(math.atan2(th_[0] - b["x"], th_[2] - b["z"])) - b["hd"])
            ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, e_ / 30.0)):.3f} 300 0 0"); ctx.inc("underfire_look")
    urgent_ = bool(oi_ and ((not oi_["ours"] and oi_["dist"] <= fight_mod.PUSH_M * (1.0 + 1.5 * hu_)) or oi_["dist"] <= fight_mod.PUSH_NEAR_M) and oi_["risk"] <= fight_mod.PUSH_RISK + (1 if hu_ >= 0.5 else 0))
    pl["uf_urg"] = urgent_   # s8t335 review: read by _uf_wood_keep
    # s8t334: a bot on its way to a wood (pl['cf']) is not ended by calm until it stands there; review: only while that walk runs (not urgent_);
    # blocked within COVER_SPACING_M of the point by a man already on it -> it counts as there
    if pl.get("cf") is not None and pl.get("cg") is not None and math.hypot(pl["cg"][0] - b["x"], pl["cg"][1] - b["z"]) <= _core34.COVER_SPACING_M and ctx.crowded(i, pl["cg"][0], pl["cg"][1], _core34.TIGHT_SPACING_M, False):
        pl["cg"] = (b["x"], b["z"]); ctx.inc("uf_conceal_short")
    cf_go_ = not urgent_ and pl.get("cf") is not None and pl.get("cg") is not None and math.hypot(pl["cg"][0] - b["x"], pl["cg"][1] - b["z"]) > 1.0
    if now - pl["last_dg"] > UF_CALM_S * (1.0 - 0.5 * hu_) and not cf_go_: return end("no more incoming fire")
    if now - pl["t0"] > (UF_CONCEAL_MAX_S if (pl.get("cf") is not None and not urgent_) else UF_MAX_S) * (1.0 - 0.6 * hu_): return end("time limit")
    if th_ and not urgent_:
        if pl.get("cg") is None and not pl.get("cg_tried"):
            # v59z93 OBJECT COVER (USER 2026-11-14: 'this should include object cover and not just terrain cover'). FACT [V s8t163 Market Garden]:
            # underfire_cover 52 / underfire_nocover 194 - the search below this block knows only the heightmap (a rise within 12 m), the town is
            # flat, so 79 % of the reactions found nothing and zig-zagged on toward the objective. NOW: first the fights' own hidden-spot search
            # (brainlib/cover.py plan_cover_g, game rays: spots 6 / 12 m around the bot in 8 directions + its terrain candidates, reachable on
            # chest and knee rays, hidden from the threat's eye standing or crouched = walls, houses, sandbags, wrecks AND terrain); it runs as a
            # background ray job (one round, ~0.3 s) on a snapshot of the bot taken at the first tick, the bot keeps moving / looking meanwhile;
            # no answer within UF_COVER_WAIT_S or no hidden spot -> the heightmap search as before [D].
            if cover_mod.ASYNC and not pl.get("air"):
                bb_ = pl.get("cv_b")
                if bb_ is None: bb_ = pl["cv_b"] = dict(b, t=(th_[0], th_[1], th_[2])); pl["cv_t"] = now
                r_ = cover_jobs.get(i, bb_, False, now)
                if r_ is COVER_PENDING and now - pl["cv_t"] < UF_COVER_WAIT_S: ctx.inc("underfire_cover_wait")
                else:
                    pl["cg_tried"] = True
                    if r_ is not None and r_ is not COVER_PENDING:
                        _ex, eye_clear_, best_ = r_   # (_ex is the game's line-of-fire flag for ITS target - not used: the own eye ray to our threat counts)
                        hit_ = "hit" in str(pl.get("why") or "") or bool(dg_ and "hit" in dg_)   # the threat's bullets DID reach this spot
                        if best_ is not None and (eye_clear_ or hit_): pl["cg"] = (best_[1], best_[2]); ctx.inc("underfire_cover_obj")
                        elif not eye_clear_ and not hit_:
                            if not _uf_here_far(i, b, bb_["t"]): pl["cg"] = (b["x"], b["z"]); ctx.inc("underfire_cover_here")   # the threat's eye cannot see this spot and nothing hit us: stay, crouch, face it
                            elif best_ is not None: pl["cg"] = (best_[1], best_[2]); ctx.inc("underfire_cover_obj"); ctx.inc("underfire_here_to_obj")   # s8t335 review: 'here' refused -> the job's hidden spot
                    if pl.get("cg") is None:
                        pl["cg"] = fighter.terrain_cover(i, b, th_[0], th_[2], th_[1] + 0.6)
                        if pl["cg"]: ctx.inc("underfire_cover_terrain")
                    ctx.inc("underfire_cover" if pl["cg"] else "underfire_nocover")
                    if ctx.rn("underfire_cover") + ctx.rn("underfire_nocover") <= 40:
                        ctx.log(f"UNDERFIRE bot{i} cover: " + (f"spot ({pl['cg'][0]:.1f},{pl['cg'][1]:.1f}) {math.hypot(pl['cg'][0] - b['x'], pl['cg'][1] - b['z']):.0f} m away, hidden from the threat at ({th_[0]:.0f},{th_[2]:.0f})" if pl["cg"] else "no hidden spot within 12 m (rays) and no terrain rise - zig-zag on")
                                + f" after {now - pl['cv_t']:.1f} s")
            else:
                pl["cg_tried"] = True; pl["cg"] = fighter.terrain_cover(i, b, th_[0], th_[2], th_[1] + 0.6)
                ctx.inc("underfire_cover" if pl["cg"] else "underfire_nocover")
        cg_ = pl.get("cg")
        if cg_ is not None:
            if math.hypot(cg_[0] - b["x"], cg_[1] - b["z"]) > 1.0:
                tg_ = cg_; cp_ = pl.get("cpath")   # s8t334: a wood behind a hedge / fence - its walked path, waypoint by waypoint
                if cp_:
                    while cp_ and math.hypot(cp_[0][0] - b["x"], cp_[0][1] - b["z"]) < 2.0: cp_.pop(0)
                    if cp_: tg_ = cp_[0]
                _look_threat(); ctx.send(f"mv {i} {tg_[0]:.2f} {tg_[1]:.2f} 1 400"); mover._wake(i, b); return
            # v59z98 (test 5 FACT [V]: bot6 sat in UNDERFIRE 15 m from the player, 0-9 deg off him, for 9 s and never saw him - 'ownSeen=4@9.4s'):
            # at its cover spot the bot crouches only when the threat is farther than UF_CLOSE_M; nearer it stands to see over the cover
            near_ = math.hypot(th_[0] - b["x"], th_[2] - b["z"]) <= UF_CLOSE_M
            if not pl.get("crouched") or pl.get("uf_near") != near_:
                if not pl.get("crouched"): pl["cg_at"] = now
                pl["crouched"] = True; pl["uf_near"] = near_; ctx.set_pose(i, "stand" if near_ else "crouch"); ctx.inc("underfire_close_stand" if near_ else "underfire_crouch")
            # v59z94 (USER 2026-11-14: cover first, 'and then subsequentially, going prone if need be'): hit again AT the cover spot -> prone there
            lh_ = hits.foot_hit(i)
            if not pl.get("prone") and lh_ and lh_[0] > pl.get("cg_at", now) + 0.3:
                pl["prone"] = True; ctx.set_pose(i, "prone"); ctx.posed.add(i); ctx.inc("underfire_cover_prone")
            err_ = wrap(math.degrees(math.atan2(th_[0] - b["x"], th_[2] - b["z"])) - b["hd"])   # locate: face the threat from the cover spot
            ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, err_ / 30.0)):.3f} 300 0 0"); return
        if pl.get("cg_tried") and UF_CONCEAL and CONCEAL is not None and not pl.get("air") and not pl.get("cf_tried"):
            pl["cf_tried"] = True; dth_ = math.hypot(th_[0] - b["x"], th_[2] - b["z"])
            def _wood_ok(x_, z_, r_):   # review: no clump at one treeline point - other men there or heading for a wood point near it
                if ctx.crowded(i, x_, z_, r_, False): return False
                return not any(j_ != i and (p_.get("cf") is not None or p_.get("cwood")) and p_.get("cg") and (p_["cg"][0] - x_) ** 2 + (p_["cg"][1] - z_) ** 2 < r_ * r_ for j_, p_ in ctx.plan.items())
            fz_ = None; pf_ = (lambda x0_, z0_, x1_, z1_: NAV.astar_xz(x0_, z0_, x1_, z1_, UF_CONCEAL_EXP)) if NAV is not None else None
            if dth_ > UF_CONCEAL_MIN_M:
                fz_ = CONCEAL.nearest(b["x"], b["z"], UF_CONCEAL_R, th_, ok=lambda x_, z_: _wood_ok(x_, z_, _core34.COVER_SPACING_M), pathfn=pf_)
                if fz_ is None and CONCEAL.why == "crowded": fz_ = CONCEAL.nearest(b["x"], b["z"], UF_CONCEAL_R, th_, ok=lambda x_, z_: _wood_ok(x_, z_, _core34.TIGHT_SPACING_M), pathfn=pf_)
            if dth_ > UF_CONCEAL_MIN_M: ctx.inc("uf_conceal_found" if fz_ else "uf_conceal_none_" + str(getattr(CONCEAL, "why", "?")))
            if fz_:
                pl["cg"] = (fz_[0], fz_[1]); pl["cf"] = now; pl["cpath"] = list(fz_[3]) if len(fz_) > 3 else None
                if pl["cpath"]: ctx.inc("uf_conceal_found_path")
                if ctx.rn("uf_conceal_found") <= 40: ctx.log(f"UNDERFIRE bot{i} no cover in reach -> wood at ({fz_[0]:.0f},{fz_[1]:.0f}) {fz_[2]:.0f} m away{' (walked path, %d waypoints)' % len(pl['cpath']) if pl['cpath'] else ''}, threat {dth_:.0f} m at ({th_[0]:.0f},{th_[2]:.0f})")
                _look_threat(); return
        if pl.get("cg_tried"):
            # v59z94 (USER 2026-11-14: 'going prone should exist as only the last option generally, as finding terrain/object cover is more
            # important'): the object / terrain search found nothing in reach and the threat's position is known -> down, facing it (was: zig-zag
            # on toward the objective upright - s8t163: 194 of 246 reactions). Seeing the shooter still ends UNDERFIRE in the main loop (fight).
            # v59z95 (USER Market Garden test 4: 'Bots should zig zag when engaging without cover instead of going prone'. FACT [V test 4 log]:
            # underfire_prone 546 of 1560 reactions with a known threat (cover found 1014)): no cover in reach -> the zig-zag below, head on
            # the threat (_look_threat) - seeing the shooter starts the fight, whose open-ground rule also moves in legs. Prone stays only for
            # a bot hit again AT its cover spot (above).
            if not pl.get("nocov_zig"):
                pl["nocov_zig"] = True; ctx.inc("underfire_nocover_zig")
                if ctx.rn("underfire_nocover_zig") <= 30: ctx.log(f"UNDERFIRE bot{i} no cover in reach -> zig-zag, looking at the threat at ({th_[0]:.0f},{th_[2]:.0f})")
    ctx.inc("underfire_advance" if urgent_ else "underfire_zigzag")   # urgent or no cover / no threat position: zig-zag toward the objective
    g0 = _obj_xz(i)
    if g0 is None and UFHOLD_ON:   # s8t506 UFHOLD. FACT [V 25 cases]: a man who holds a place without an objective ended his reaction 'no objective after 0.0 s', one stood up from his crouch; 22 were under fire again
        if not th_: ctx.set_pose(i, "crouch"); ctx.inc("underfire_hold_low"); return   # within 10 s. RULE [D] (switch ufhold): he sidesteps across the line of fire, or crouches when he does not know where it comes from
        dx_, dz_ = th_[0] - b["x"], th_[2] - b["z"]; n_ = max(1.0, math.hypot(dx_, dz_)); s_ = pl.get("sd", 1); g0 = (b["x"] - s_ * dz_ / n_ * 20.0, b["z"] + s_ * dx_ / n_ * 20.0); ctx.inc("underfire_hold_side")
    if g0 is None: return end("no objective")
    sg = pl.get("sg")
    if sg is None or math.hypot(sg[0] - b["x"], sg[1] - b["z"]) < 0.8 or now >= pl.get("sw_t", 0):
        side = -pl.get("sd", 1); brg = math.atan2(g0[0] - b["x"], g0[1] - b["z"]) + side * math.radians(fight_mod.OPEN_ZIG_DEG)
        pl["sd"] = side; pl["sg"] = (b["x"] + math.sin(brg) * fight_mod.OPEN_LEG_M, b["z"] + math.cos(brg) * fight_mod.OPEN_LEG_M); pl["sw_t"] = now + fight_mod.OPEN_LEG_S
    _look_threat(); ctx.send(f"mv {i} {pl['sg'][0]:.2f} {pl['sg'][1]:.2f} 1 400"); mover._wake(i, b)
# v59z94 HIT -> REACT NOW (USER 2026-11-14: 'make it so a bot automatically seeks cover/engages when he gets shot' - 'Add them'). FACTS [V s8t163]:
# the under-fire reaction starts only from OBJ / OBJHOLD / HOLD, on a 0.5 s check, and not within UF_COOL_S 4 s of the last one (bot45: end
# 23:37:23, next start 23:37:27, hit 23:37:28); 13 of the player's 67 hits met bots in WIN / NOCOVER / HUNT (no reaction path); bot39 was shot
# from 28 m by a player inside its weapon range and ran for cover. RULE [D]: a NEW hit (hits.last_hit) on a bot that sees no enemy, in any of
# UF_HIT_STATES, is handled in the same tick, no cooldown: 1. the shooter is known (the game's hit row / perception.danger), on foot and inside
# the bot's weapon range -> the bot fights him (fight.start: firing spot with cover, side-peek or face him - its own rules); 2. otherwise the
# under-fire reaction (object / terrain cover, then prone). Fights (FIGHT / FMOVE / vehicle fights), boarding, engineers' jobs, grenade throws,
# building walks and swimmers keep their own rules.
UF_HIT_STATES = ("OBJ", "OBJHOLD", "HOLD", "WIN", "WINHOLD", "HUNT", "NOCOVER", "FSEARCH", "HEALGO", "SUPPLY", "UNDERFIRE", "KITGO")   # s8t332: + KITGO
UF_HIT_FRESH_S = 1.5
hit_seen = {}
def _uf_shooter(dg_):
    """the enemy a perception.danger reason names -> its key (perception.HUMAN or a bot index) or None"""
    if "human" in dg_:
        from brainlib.perception import HUMAN as _H_; return _H_
    for tok in dg_.replace(",", " ").split():
        if tok.isdigit() and perc._obj(int(tok)): return int(tok)
    return None
# s8t367 HITSWITCH (USER 2026-12-08 Wake test: 'I would fire shots that hit at a soldier crouching in the open, and he wouldn't target me (being
# the nearest most immediate threat) nor would the soldier zig zag or move to cover away from my shots'). FACTS [V Wake 2026-12-07 23:49 log,
# scratch humanhit.py]: ~24 hit bursts by the player at 24-325 m, most with no reaction line within 3 s - the victims were in FIGHT / FMOVE /
# FSEARCH or saw another enemy, and hit_react returned at once for those (sees_enemy / state gate); a FIGHT kept its own target (pl['tk']).
# RULE [D] (switch hitswitch): a fresh hit by a named on-foot shooter inside the bot's weapon range, on a bot that fights or sees another enemy:
# the shooter becomes the target unless the current one is PRIO_SHOOTER_M nearer - FIGHT: the fight's target switches in place and its danger
# check runs at once (open fight under a hit -> cover try / moving legs, fight.update); FMOVE / FSEARCH / WIN / HUNT or another state with an
# enemy in sight: a new fight on the shooter (fight.start: firing spot with cover / side-peek / open legs), once per HS_COOL_S. 0 = as before
HIT_SWITCH = _flag("hitswitch", True)
HS_STATES = ("FIGHT", "FMOVE", "FSEARCH", "WIN", "HUNT")
HS_COOL_S = 3.0
# review s8t367 [1]: with another enemy in sight only travel / hold states switch - VFIGHT / VCOVER / VEXP / REPAIR / MINE / DISARM / GREN / DOORGREN /
# HEALGO / SUPPLY / KITGO / BOARD ... have their own end functions (vfight.end 'aimpw 0', engineer._end, cools) and keep rules, run after hit_react
HS_FREE = ("OBJ", "OBJHOLD", "HOLD", "WIN", "WINHOLD", "HUNT", "NOCOVER", "UNDERFIRE", "MOVE", "BREAK")
HS_SPOT_NEAR_M = 3.0   # [D] review [4]: an FMOVE this near its firing spot keeps walking (the coming fight takes the shooter)
hs_cool = {}
def _hit_switch(i, b, pl, now):
    """s8t367: -> True when this tick is used up (a new fight on the shooter), None when the target was switched in place, else False"""
    if pl.get("bld") or pl.get("climb") or pl.get("swim_exit") or pl.get("air") or pl.get("state") in ("BOARD", "LCEXIT", "STEAL", "BREACH"): return False
    dg_ = perc.danger(i, b, now, hits)
    if not dg_ or "hit" not in dg_: return False
    sk_ = _uf_shooter(dg_)
    if sk_ is None: return False
    so_ = perc._obj(sk_)
    if not so_ or so_.get("x") is None: return False
    if VEH_ON and any(sk_ in (v_.get("crew") or []) or sk_ in (v_.get("pcrew") or []) for v_ in veh.v.values()): return False
    rb_ = (getattr(fighter, "rblock", None) or {}).get(i)
    if rb_ and rb_[0] == sk_ and now < rb_[1]: ctx.inc("hitswitch_rblock"); return False
    st0 = pl.get("state")   # the target this state works on: a fight's own key / the coming fight's key (fight.start keeps it in tk_pending) / the current pick
    if st0 in ("FMOVE", "FSEARCH"): cur_ = (getattr(fighter, "tk_pending", None) or {}).get(i)
    elif st0 in HS_STATES: cur_ = pl.get("tk") if pl.get("tk") is not None else b.get("tb")
    else: cur_ = b.get("tb")
    d_sh = math.hypot(so_["x"] - b["x"], so_["z"] - b["z"])
    if cur_ == sk_:
        if st0 == "FIGHT": pl["dg_t"] = 0.0   # already his target: the danger check now (cover try / moving legs)
        return False
    oc_ = perc._obj(cur_) if cur_ is not None and not isinstance(cur_, tuple) else None
    import brainlib.perception as _pm67
    if oc_ and oc_.get("x") is not None and math.hypot(oc_["x"] - b["x"], oc_["z"] - b["z"]) < d_sh - _pm67.PRIO_SHOOTER_M:
        ctx.inc("hitswitch_keep_nearer"); return False
    if now < hs_cool.get(i, 0.0): ctx.inc("hitswitch_cool"); return False   # review [3]: one switch per HS_COOL_S (two shooters hitting in turn: no ping-pong)
    t0_, tb0_ = b.get("t"), b.get("tb")
    b["t"] = (so_["x"], so_["y"], so_["z"]); b["tb"] = sk_
    if not fighter.in_range(i, b) or fighter.at_hold(i, b):
        b["t"], b["tb"] = t0_, tb0_; ctx.inc("hitswitch_far"); return False
    ti_ = perc._team(i)
    if ti_ in (1, 2):
        try: perc._report(ti_, sk_, now, "fire")
        except Exception: ctx.inc("hitswitch_report_exc")
    last_tb[i] = sk_; rf_cool[(i, sk_)] = now + RF_COOL_S; hs_cool[i] = now + HS_COOL_S   # farkeep: the fight keeps him at his reported spot while he is unseen
    sp_ = pl.get("target") if st0 == "FMOVE" else None
    near_spot_ = sp_ is not None and math.hypot(sp_[0] - b["x"], sp_[1] - b["z"]) <= HS_SPOT_NEAR_M
    if st0 in ("FSEARCH", "FMOVE") and (st0 == "FSEARCH" or near_spot_):
        # review [2] / [4]: a running spot search (fighter.pend - a new start would be refused) or a walk nearly at its spot keeps going; the fight it
        # begins takes the shooter (fight.begin pops tk_pending)
        tkp_ = getattr(fighter, "tk_pending", None)
        if tkp_ is None: fighter.tk_pending = tkp_ = {}
        tkp_[i] = sk_; ctx.inc("hitswitch_pending")
        if ctx.rn("hitswitch_pending") <= 40: ctx.log(f"HITSWITCH bot{i} ({st0} on {cur_}): {dg_}, {d_sh:.0f} m, in weapon range -> the coming fight takes the shooter")
        return None
    if st0 == "FIGHT":
        pl["tk"] = sk_; pl["dg_t"] = 0.0; pl["seen"] = now; ctx.inc("hitswitch_fight")
        if ctx.rn("hitswitch_fight") <= 40: ctx.log(f"HITSWITCH bot{i} (FIGHT on {cur_}): {dg_}, {d_sh:.0f} m, in weapon range -> target switched to the shooter")
        return None
    release(i, now); ctx.plan.pop(i, None)
    try: nav3d.leave(i, now, "hit")
    except Exception: pass
    fighter.start(i, now, f"hit: turns on the shooter ({dg_})", b); ctx.inc("hitswitch_start")
    if ctx.rn("hitswitch_start") <= 40: ctx.log(f"HITSWITCH bot{i} ({st0}, target {cur_}): {dg_}, {d_sh:.0f} m, in weapon range -> fights the shooter ({(ctx.plan.get(i) or {}).get('state')})")
    return True
def hit_react(i, b, pl, now, sees_enemy):
    """-> True when this tick is used up (the caller goes to the next bot)"""
    lh = hits.foot_hit(i)   # v59z117: not a hit from a plane
    if not lh or lh[0] <= hit_seen.get(i, 0.0): return False
    hit_seen[i] = lh[0]
    if HIT_SWITCH and pl is not None and now - lh[0] <= UF_HIT_FRESH_S and (pl.get("state") in HS_STATES or (sees_enemy and pl.get("state") in HS_FREE)):   # review [1]: jobs with their own end rules (VFIGHT, REPAIR, GREN, MINE, HEALGO ...) keep them
        r_hs = _hit_switch(i, b, pl, now)
        if r_hs: return True
        if r_hs is None or pl.get("state") not in UF_HIT_STATES: return False   # None = switched in place (FIGHT / the coming fight)   # FIGHT / FMOVE keep their own rules (a FIGHT may have switched its target above)
    if now - lh[0] > UF_HIT_FRESH_S or sees_enemy or pl is None or pl.get("state") not in UF_HIT_STATES: return False
    if pl.get("bld") or pl.get("climb") or pl.get("swim_exit") or pl.get("air"): return False
    dg_ = perc.danger(i, b, now, hits)
    if not dg_ or "hit" not in dg_: return False
    th_ = _uf_threat(dg_); sk_ = _uf_shooter(dg_) if th_ else None; st0 = pl["state"]
    if sk_ is not None:
        so_ = perc._obj(sk_)   # his own body position = he is on foot (a player in a vehicle: no return fire with a rifle)
        in_veh_ = bool(VEH_ON and any(sk_ in (v_.get("crew") or []) or sk_ in (v_.get("pcrew") or []) for v_ in veh.v.values()))   # crew lists hold bot indices and 'H' (= perception.HUMAN); pcrew = person rows
        if so_ is not None and not in_veh_:
            b["t"] = (so_["x"], so_["y"], so_["z"]); b["tb"] = sk_
            if fighter.in_range(i, b):
                release(i, now); ctx.plan.pop(i, None); last_tb[i] = sk_
                try: nav3d.leave(i, now, "hit")
                except Exception: pass
                fighter.start(i, now, f"returning fire ({dg_})", b); ctx.inc("hit_return_fire")
                if ctx.rn("hit_return_fire") <= 40:
                    ctx.log(f"HITREACT bot{i} ({st0}): {dg_}, {math.hypot(so_['x'] - b['x'], so_['z'] - b['z']):.0f} m, in weapon range -> returns fire ({(ctx.plan.get(i) or {}).get('state')})")
                return True
    if st0 == "UNDERFIRE":   # already reacting: the new hit refreshes it (underfire_step goes prone at its cover spot)
        pl["last_dg"] = now
        if th_: pl["threat"] = th_
        return False
    release(i, now)
    try: nav3d.leave(i, now, "hit")
    except Exception: pass
    ctx.plan[i] = dict(state="UNDERFIRE", t0=now, last_dg=now, why=dg_, threat=th_, air=False); ctx.inc("underfire_start"); ctx.inc("underfire_hit_start")
    if ctx.rn("underfire_hit_start") <= 40:
        ctx.log(f"HITREACT bot{i} ({st0}): {dg_} - " + ("shooter out of weapon range / in a vehicle" if sk_ is not None else "shooter unknown") + " -> cover (UNDERFIRE)")
    return True
# s8t333 RETURN FIRE ON A NEAR MISS (USER FH Foy 03:06: 'they did not seem to react to my threat nor fire back until they got way too close - but by
# that point, I usually already shot them'). FACTS [V log bf42brain_20261203_030619_foy_s8t333, 03:17:24-03:17:48]: 'UNDERFIRE bot49 (OBJ): human fires
# toward us (1 deg), 202 m' then 'UNDERFIRE bot49 aborted: sees 33' - nine bots under the user's fire at 81-242 m (K98 range 305 m) went to UNDERFIRE
# and dropped it the next tick because another enemy was in sight, back to OBJ (no fight started there); bot49 fought 19 s later; only a HIT
# returned fire (hit_react: hit_return_fire 9 in the round) - in FH one hit is usually the death (LETHAL: 1.14 hits per kill). NOW [D]: (1) at the
# under-fire start a named shooter (perception.danger: 'human fires toward us', 'human fired nearby', 'targeted by N', 'N fires toward us', 'N hit
# a teammate') on foot and within the bot's weapon range is fought at once (fight.start: a firing spot with cover / side-peek / face him), once per
# RF_COOL_S per shooter (an unseen shooter's fight ends LOST_S later - then the cover reaction as before); (2) an UNDERFIRE ended by another enemy in
# sight starts its fight in that tick (the seen target when it is in range, else the shooter). Building walks / climbs / swim exits keep their rules.
# switch 'uffire' (0 = as before)
UF_FIRE = _flag("uffire", True)
RF_COOL_S = 8.0
rf_cool = {}
def return_fire(i, b, pl, now, dg_, st0):
    """s8t333: -> True when bot i started a fight against the shooter named in the danger reason dg_ (on foot, within its weapon range)"""
    if not UF_FIRE or not dg_ or "air raid" in dg_: return False
    if pl and (pl.get("bld") or pl.get("climb") or pl.get("swim_exit") or pl.get("air")): return False
    sk_ = _uf_shooter(dg_)
    if sk_ is None or now < rf_cool.get((i, sk_), 0.0): return False
    rb_ = (getattr(fighter, "rblock", None) or {}).get(i)   # review [1]: a fight the arbiter / blocked rays just ended on him stays ended (rblock_skip)
    if rb_ and rb_[0] == sk_ and now < rb_[1]: ctx.inc("uf_return_rblock"); return False
    so_ = perc._obj(sk_)
    if not so_ or so_.get("x") is None: return False
    if VEH_ON and any(sk_ in (v_.get("crew") or []) or sk_ in (v_.get("pcrew") or []) for v_ in veh.v.values()): return False   # a player in a vehicle: no rifle duel
    t0_, tb0_ = b.get("t"), b.get("tb")
    b["t"] = (so_["x"], so_["y"], so_["z"]); b["tb"] = sk_
    if not fighter.in_range(i, b) or fighter.at_hold(i, b):
        b["t"], b["tb"] = t0_, tb0_; ctx.inc("uf_return_far"); return False
    rf_cool[(i, sk_)] = now + RF_COOL_S
    # review [0]: the shooter can be beyond the bot's own sight / perception.synth's ENGAGE_M 80 m - his team learns where he is (team memory keeps
    # him 'known' LIVE_S, his further shots refresh it) and the target choice keeps the fight's target through FSEARCH (tk_pending)
    ti_ = perc._team(i)
    if ti_ in (1, 2):
        try: perc._report(ti_, sk_, now, "fire")
        except Exception: ctx.inc("uf_report_exc")
    release(i, now); ctx.plan.pop(i, None); last_tb[i] = sk_
    try: nav3d.leave(i, now, "fire")
    except Exception: pass
    fighter.start(i, now, f"returning fire ({dg_})", b); ctx.inc("uf_return_fire")
    if ctx.rn("uf_return_fire") <= 40:
        ctx.log(f"RETFIRE bot{i} ({st0}): {dg_} - shooter {sk_} {math.hypot(so_['x'] - b['x'], so_['z'] - b['z']):.0f} m, in weapon range -> returns fire ({(ctx.plan.get(i) or {}).get('state')})")
    return True
# s8t334 FAR RETURN FIGHT KEEPS ITS SHOOTER (FACT [V r334 analysis C]: 124 of 246 return fights against shooters at 150 m+ lasted 1 s or less - 101
# 'threat gone': the target choice kept a fight's target only while perception.known (a sighting / team report < LIVE_S 2 s) and synth reaches 80 m;
# the bot then walked on upright in the open). NOW [D]: while rf_cool runs for (bot, shooter) the fight's target stays the shooter at his last
# team-memory report (younger than perception.MEM_S) while he stays within FAR_KEEP_MOVED_M of that spot; the target is his body as the tgt_keep
# branch sets it (review: a target at the remembered spot kept the fight's sight ray clear in open ground, so its lost-sight timer never ran) - the
# fight's lost-sight timer ends it when he drops out of sight, the gate when he relocates. Switch 'farkeep'.
FAR_KEEP = _flag("farkeep", True)
FAR_KEEP_MOVED_M = 5.0
def _far_keep(i, b, tk, now):
    if now >= rf_cool.get((i, tk), 0.0): return False
    m_ = (perc.mem.get(perc._team(i)) or {}).get(tk)
    import brainlib.perception as _pm34
    if m_ is None or now - m_[3] >= _pm34.MEM_S: return False
    o_ = perc._obj(tk)
    if not o_ or o_.get("x") is None: return False
    if math.hypot(o_["x"] - m_[0], o_["z"] - m_[2]) > FAR_KEEP_MOVED_M: ctx.inc("tgt_keep_retfire_moved"); return False
    b["t"] = (o_["x"], o_["y"], o_["z"]); b["tb"] = tk; ctx.inc("tgt_keep_retfire"); return True
# s8t334 CLOSE ENEMY BEFORE THE SEARCH (USER FH Foy 2026-12-03: 'a little slower in close range engagements'). FACTS [V r334 analysis A]: FSEARCH stands
# with no fire until its rays answer (up to 1.6 s), FMOVE walks to its spot with no fire, and neither looked at a NEW enemy in sight; HUMANNEAR: 12
# samples of bots within 15 m of the user in FMOVE / FSEARCH / HUNT (0 the round before) - bot58 at 19:23:55 in FMOVE 0.2 s after seeing the user at
# 9.2 m. NOW [D]: an enemy this bot saw < 0.3 s ago within CLOSE_PRE_M (on foot, in weapon range, not the search's own target) -> the search / walk
# is dropped and the fight begins where it stands (once per CLOSE_PRE_GAP_S). Switch 'closepre'.
CLOSE_PRE = _flag("closepre", True)
CLOSE_PRE_M, CLOSE_PRE_GAP_S = 30.0, 1.0
# s8t334: in a lethal mod (one hit kills at any range) the search's OWN target, seen < 0.3 s ago within CLOSE_PRE_M, also ends an FSEARCH once it has
# run CLOSE_OWN_S - a firing-spot search at 10-30 m may wait up to SEARCH_MAX_S 1.5 s without a shot (fsearch_close_own). Switch 'closeown'.
CLOSE_OWN_S = 0.4 if (LETHAL_LONG and _flag("closeown", True)) else None
# s8t335 (FACT [V r335 analysis A]: _close_pre never ended an FMOVE for its own target - the walk to a spot ran a median 1.6 s, p90 3.4 s, without a shot;
# fmove_close_preempt 11-29 a round): the own-target rule also ends an FMOVE that has run CLOSE_OWN_S with more than CLOSE_OWN_LEFT_M left to walk.
# Switch 'closeownmove'.
CLOSE_OWN_FMOVE = CLOSE_OWN_S is not None and _flag("closeownmove", True)
CLOSE_OWN_LEFT_M = 2.5
closepre_t = {}
def _close_pre(i, b, pl, now):
    if pl["state"] == "FMOVE": pl.setdefault("mv_t0", now)   # s8t335 review: the walk's own start (its t0 is the search's start)
    if b.get("t") is None or b.get("tb") is None or b.get("seated") == 1 or b.get("veh") not in (None, "0x00000000", "0"): return False
    sv_ = perc.seen.get(i)
    if sv_ is None or sv_[0] != b["tb"] or now - sv_[1] > 0.3: return False
    own_ = b["tb"] == (getattr(fighter, "tk_pending", None) or {}).get(i)
    if own_ and not (CLOSE_OWN_S is not None and ((pl["state"] == "FSEARCH" and now - pl.get("t0", now) >= CLOSE_OWN_S) or (CLOSE_OWN_FMOVE and pl["state"] == "FMOVE"
            and not pl.get("kp") and ctx.rl_until.get(i, 0) <= now and now - pl.get("mv_t0", now) >= CLOSE_OWN_S   # s8t335 review: not a reload / cover walk
            and pl.get("target") is not None and math.hypot(pl["target"][0] - b["x"], pl["target"][1] - b["z"]) > CLOSE_OWN_LEFT_M))): return False
    d_ = math.hypot(b["t"][0] - b["x"], b["t"][2] - b["z"])
    if d_ > CLOSE_PRE_M or now - closepre_t.get(i, -1e9) < CLOSE_PRE_GAP_S or not fighter.in_range(i, b): return False
    closepre_t[i] = now; st_ = pl["state"]
    e_ = (getattr(fighter, "pend", None) or {}).pop(i, None)
    if e_ is not None:
        try: e_["g"].close()
        except Exception: pass
        if e_.get("gm"): ctx.ray_take(e_["gm"], False)   # s8t334 (review): the dropped search's queued rays
    fighter.__dict__.setdefault("tk_pending", {})[i] = b["tb"]
    fighter.begin(i, now, f"close enemy {b['tb']} at {d_:.0f} m in sight (was {st_})", True, None); fighter.engage(i, b, ctx.plan[i], now)
    ctx.inc("fsearch_close_preempt" if st_ == "FSEARCH" else "fmove_close_preempt")
    if own_: ctx.inc("fsearch_close_own" if st_ == "FSEARCH" else "fmove_close_own")
    ctx.inc("closepre_log")
    if ctx.rn("closepre_log") <= 30: ctx.log(f"CLOSEPRE bot{i} {st_} -> FIGHT on {b['tb']} at {d_:.1f} m (seen {now - sv_[1]:.2f} s ago{', the search own target after %.1f s' % (now - pl.get('t0', now)) if own_ else ''})")
    return True

def _same_ground(b, o):
    """v59z219: both soldiers stand on the terrain (within 2 m of it) - their height difference is a slope, not a bridge / roof / floor"""
    try: return abs(b["y"] - b["terr"]) < 2.0 and abs(o["y"] - o["terr"]) < 2.0
    except (KeyError, TypeError): return False
def healgo_step(i, b, pl, now):
    """v52: walk to the hurt teammate pl['tj'] until the game's heal radius is reached, then heal (medic.wants -> HEAL)."""
    ply_ = pl["tj"] == "H"   # s8t368 MEDICCALL (rule at brainlib/cmdsupport.py MEDIC_CALL_ON): the player's call - walk to ctx.human_pos
    if ply_:
        hp_ = getattr(ctx, "human_pos", None); o = {"x": hp_[0], "y": hp_[1], "z": hp_[2], "kind": 2} if hp_ is not None else None; h = (1.0, 2.0)
    else: o = ctx.bots.get(pl["tj"]); h = health.hp.get(pl["tj"])
    if o is None or o["kind"] != 2 or h is None or h[0] <= 0 or h[1] - h[0] < 0.5:
        ctx.log(f"HEALGO end bot{i}: target bot{pl['tj']} gone / healed after {now - pl['t0']:.1f} s"); ctx.inc("healgo_end_gone"); release(i); ctx.plan.pop(i, None); return
    if now - pl["t0"] > pl.get("max_s", HEALGO_MAX_S):
        ctx.log(f"HEALGO end bot{i}: time limit"); ctx.inc("healgo_end_time"); medic.go_note(i, pl["tj"], now); release(i); ctx.plan.pop(i, None); return
    d = math.dist((b["x"], b["y"], b["z"]), (o["x"], o["y"], o["z"]))
    if d <= pl["r"] - 0.5:
        if ply_: ctx.inc("healgo_reached_player"); ctx.log(f"HEALGO bot{i} reached the player ({d:.1f} m) after {now - pl['t0']:.1f} s"); medic.start_player(i, b, now); return
        tg = medic.wants(i, b, now)
        if tg: ctx.inc("healgo_reached"); ctx.log(f"HEALGO bot{i} reached bot{pl['tj']} ({d:.1f} m) after {now - pl['t0']:.1f} s"); medic.go_reached(i, pl["tj"]); medic.start(i, b, tg, now); return
    r = engineer.walk(i, b, pl, (round(o["x"], 1), round(o["z"], 1)), now)
    if r == "nopath": ctx.log(f"HEALGO end bot{i}: no path to bot{pl['tj']}"); ctx.inc("healgo_end_nopath"); medic.go_note(i, pl["tj"], now); release(i); ctx.plan.pop(i, None)
def _med_far(i, b, sv_h, now):
    """s8t364 medeager (FACTS / RULES at brainlib/medic.py MED_EAGER_ON): True when the enemy medic i sees is far (repair_ok: >= REPAIR_ENEMY_M, no danger) -
    a heal / heal walk starts and goes on; False with the switch off (every enemy in sight stops them, as before)"""
    if not medic.eager() or not sv_h: return False
    o_ = perc._obj(sv_h[0])
    return bool(o_) and repair_ok(i, b, math.hypot(o_["x"] - b["x"], o_["z"] - b["z"]), now)
GOTO3D = None; goto_bots = {}; goto_done_bots = set()   # v47m: bots already used by the test
try:
    _g = _sw.raw("goto3d").split()
    GOTO3D = (float(_g[0]), float(_g[1]), float(_g[2]), int(_g[3]), int(_g[4]) if len(_g) > 4 else 0)   # v47j: optional team (g3g: front line)
except (OSError, ValueError, IndexError): pass
# v49z TEST MODES (step 5, DLL v97; files off by default):
# mgtest.txt = 'x y z n team' -> goto3d picking, but the goal is a gun's ENTRY POINT: 2D walk to the nearest open cell, straight final approach to
#   the entry xz, then DLL 'use' (E with the human's rules), 'use' again MG_HOLD_S later (exit). Logs MGTEST lines. Needs goto3d.txt empty.
# jumpprobe.txt = 'n' -> n OBJ walkers on open ground (2D, not near buildings' upper floors) get one DLL 'jump i 150'; JUMPT logs the rise.
MGTEST = False; MG_HOLD_S = 6.0; mg_exit = {}; mg_gun = {}; MG_REAR = None; MG_REAR_M = 2.0   # [D] rear approach point 2 m behind the entry
try:
    _m = _sw.raw("mgtest").split()
    if len(_m) >= 4 and GOTO3D is None:
        GOTO3D = (float(_m[0]), float(_m[1]), float(_m[2]), int(_m[3]), int(_m[4]) if len(_m) > 4 else 0); MGTEST = True
        if len(_m) >= 7:   # gun forward (fx fz): approach from the REAR (USER 2026-10-31: guns are entered from behind; wr2 route came in from behind)
            _fx, _fz = float(_m[5]), float(_m[6]); MG_REAR = (GOTO3D[0] - MG_REAR_M * _fx, GOTO3D[2] - MG_REAR_M * _fz)
except (OSError, ValueError, IndexError): pass
JUMPPROBE = 0; jprobe = {}
try: JUMPPROBE = int(_sw.raw("jumpprobe").split()[0])
except (OSError, ValueError, IndexError): pass
def _use_reply(d):
    vfight._use_reply(d); crew.on_use(d)   # v53: core.Ctx hands a packet to the FIRST handler whose prefix matches - VehFight's own 'use ' handler
    gunuse.on_use_reply(d)                  #      (registered first, v52q) hid every 'use' reply from this one (gunuse, SEATEXIT / GUNUSE logs)
    try: j_ = int(d.split()[1])
    except (IndexError, ValueError): j_ = None
    if MGTEST: ctx.log("MGTEST reply: " + d.strip()); ctx.inc("mg_use_replies")
    elif j_ in seat_exit: ctx.log("SEATEXIT reply: " + d.strip()); ctx.inc("seat_exit_reply_" + (d.split()[2] if len(d.split()) > 2 else "x")[:12])
    elif j_ in gunuse.walk or "exited" in d or "entered" in d: ctx.log("GUNUSE reply: " + d.strip())
from brainlib import apartway, climbout, geostep, oneway, winpose   # s8t510
def _jump_reply(d): ctx.inc("jump_replies"); climbout.sent(mover, d, time.time()) if mover is not None else None; (ctx.log("JUMPT reply: " + d.strip()) if ctx.stats.get("jump_replies", 0) <= 12 else None)
ctx.on("use ", _use_reply); ctx.on("jump ", _jump_reply)
ctx.on("tree ", lambda d: ctx.log("TREE " + d.strip()[:3000]))   # v53l (DLL v102j 'tree i': seat subtree depth:vt:template:firstChild[:in yaw/pitch])
def mg_tick(now):
    """v49z: exits for MGTEST bots (the brain releases seated bots, so this runs outside the plans) + seated state log."""
    for i, g in list(goto_bots.items()):   # objective_step returns early for seated bots -> catch the entry here
        b = ctx.bots.get(i)
        if b and g.get("phase") == "final" and not g.get("done") and (b.get("seated") == 1 or b.get("bseat") == 1):
            g["done"] = True; ctx.inc("mg_seated")
            if not GUNNER_ON: mg_gun[i] = dict(t0=now, ph="cal0", tp=now)   # v50a: with the gunner on, the gunner runs the bot
            ctx.log(f"MGTEST bot{i} SEATED {now - g.get('tf', now):.1f} s into the final approach: veh {b.get('veh')} bseat {b.get('bseat')} body {b.get('bpos')} gun {b.get('gun')} yaw {b.get('gyaw')} pitch {b.get('gpitch')} limits {b.get('glim')}")
    for i, g in list(mg_gun.items()):
        b = ctx.bots.get(i)
        if b is None or now - g["t0"] > 30.0 or gun_step(i, b, g, now):
            mg_gun.pop(i, None); ctx.send(f"ctl {i} 0 0 0"); mg_exit[i] = (now + 0.5, False); ctx.log(f"MGTEST bot{i} gunner check over -> exit")
    for i, (t, logged) in list(mg_exit.items()):
        b = ctx.bots.get(i)
        if b and not logged and now - (t - MG_HOLD_S) > 0.6:
            mg_exit[i] = (t, True); ctx.log(f"MGTEST bot{i} 0.6 s after use: seated {b.get('seated')} veh {b.get('veh')} body {b.get('bpos')}")
        if now >= t:
            ctx.send(f"use {i}"); mg_exit.pop(i, None); ctx.log(f"MGTEST bot{i} exit use sent (seated {b.get('seated') if b else '?'})")
def gun_step(i, b, g, now):
    """v49z MGTEST gunner check (DLL v99 B fields 30-34): calibrate lookX / lookY -> yaw / pitch rate, sweep the gun to bundle yaw +40 / -40 / 0
    with a P controller, fire a 1 s burst, then exit. GUN log lines. Returns True when finished."""
    gy, gp = b.get("gyaw"), b.get("gpitch")
    if gy is None or gp is None:
        if now - g["t0"] > 2.0: ctx.log(f"GUN bot{i} no gun fields (veh {b.get('veh')}) - exit"); return True
        return False
    ph, t = g["ph"], now - g["tp"]
    def nxt(p): g["ph"] = p; g["tp"] = now
    lx = ly = 0.0; fire = 0
    if ph == "cal0": g["y0"], g["p0"] = gy, gp; nxt("calx"); lx = 1.0
    elif ph == "calx":
        lx = 1.0
        if t >= 0.6: g["rx"] = (gy - g["y0"]) / t; g["y0"], g["p0"] = gy, gp; nxt("caly"); ly = 1.0; lx = 0.0
    elif ph == "caly":
        ly = 1.0
        if t >= 0.6: g["ry"] = (gp - g["p0"]) / t; ctx.log(f"GUN bot{i} calibration: lookX +1 -> yaw {g['rx']:+.1f} deg/s, lookY +1 -> pitch {g['ry']:+.1f} deg/s"); nxt("aim"); g["k"] = 0
    elif ph in ("aim", "fire"):
        tg = [(40.0, 0.0), (-40.0, 0.0), (0.0, 0.0)][min(g["k"], 2)]
        ey, ep = tg[0] - gy, tg[1] - gp
        if abs(g.get("rx", 0)) > 1: lx = max(-8.0, min(8.0, ey / (g["rx"] * 0.15)))
        if abs(g.get("ry", 0)) > 1: ly = max(-8.0, min(8.0, ep / (g["ry"] * 0.15)))
        if ph == "fire":
            fire = 1
            if t >= 1.0: ctx.log(f"GUN bot{i} burst done (1 s) yaw {gy:.1f} pitch {gp:.1f}"); return True
        elif abs(ey) < 2.0 and abs(ep) < 2.0 and t > 0.3:
            ctx.log(f"GUN bot{i} reached yaw {tg[0]:+.0f} in {t:.2f} s (yaw {gy:.1f} pitch {gp:.1f}, gun fwd {b.get('gun')})"); g["k"] += 1; g["tp"] = now
            if g["k"] >= 3: nxt("fire")
        elif t > 4.0: ctx.log(f"GUN bot{i} TIMEOUT aiming at yaw {tg[0]:+.0f}: yaw {gy:.1f} pitch {gp:.1f} lookX {lx:.2f}"); g["k"] += 1; g["tp"] = now; (nxt("fire") if g["k"] >= 3 else None)
    if now - g.get("tl", 0) > 0.25: g["tl"] = now; ctx.log(f"GUN bot{i} {g['ph']} yaw {gy:.1f} pitch {gp:.1f} lookX {lx:.2f} lookY {ly:.2f} fire {fire}")
    ctx.send(f"ctl {i} 0 {lx:.3f} 400 {fire} {ly:.3f}")
    return False
VEHGUN = _flag("vehgun", True)   # v51a: vehicle MG seats run by the gunner (switch vehgun.txt)
gun_leaving = {}   # v50c: botIdx -> time the gunner decided to leave (t99e: E within the 1 s use cool-down answered 'cooldown', the bot stayed seated,
                  # the gunner re-mounted next tick and left again - up to 10x in a second); E is resent every 1.1 s until the bot is out (5 s cap)
def ngun_tick(now):
    """v50d: kind-1 rows at a stationary gun spawner (a native bot driving the gun = its gunner) -> perception sees that gunner as a soldier at the
    seat point (spawner position + yaw, the team's gun template seat from guns_<mod>.json). Team from hits.team (unknown -> not listed)."""
    ng = {}
    for e, b in ctx.bots.items():
        if b["kind"] == 2 and b.get("bseat") == 1 and b.get("bpos") and b["bpos"][0] != "-":
            # v57 (USER 2026-11-02: attacking bots must target the man on an AT gun / MG): a seated (kind-2) gunner is seen at his BODY (B bpos,
            # the gunner's own seat point - gunner.py), not at the gun's position the row carries while seated
            try: px_, py_, pz_ = (float(q) for q in b["bpos"])
            except (TypeError, ValueError): continue
            if any(math.hypot(sp["pos"][0] - px_, sp["pos"][2] - pz_) < 3.0 for sp in gunner.map):
                ng[e] = dict(kind=2, x=px_, y=py_, z=pz_, hd=b.get("hd", 0.0), t=None, ngun=True, seat_off=None)
            continue
        if b["kind"] != 1: continue
        for sp in gunner.map:
            if math.hypot(sp["pos"][0] - b["x"], sp["pos"][2] - b["z"]) > 1.5: continue
            tm = hits.team.get(e)
            if tm not in (1, 2): ctx.inc("ngun_noteam"); break
            pco = (sp.get("byTeam", {}).get(str(tm)) or {}).get("pco"); seat = (gunner.tpl.get(pco) or {}).get("seat")
            if not seat: break
            fx, fz = sp["fwd"]; rx, rz = fz, -fx
            ng[e] = dict(kind=2, x=b["x"] + rx * seat[0] + fx * seat[2], y=b["y"] + seat[1], z=b["z"] + rz * seat[0] + fz * seat[2], hd=sp["yaw"], t=None, ngun=True, seat_off=seat)
            break
    for e in ng:
        if e not in perc.ngun: ctx.inc("ngun_new"); ctx.log(f"NGUN bot{e} team {hits.team.get(e)} gunner of the gun at ({ctx.bots[e]['x']:.0f},{ctx.bots[e]['z']:.0f}) -> target at the seat point")
    perc.ngun = ng
    # v59z170 THE PLAYER ON A STATIONARY GUN (USER 2026-11-22 19:40 notes: 'At the end of the round, Bots seemed to miss every shot targeted at me as I
    # was on the MG42 emplacement in the bunker. The only shots that connected were the rockets'. FACTS [V log]: HUMANVEH Stationary_mg42 at (955,83,
    # 450) = the spawner's gun position (954.7,82.7,449.6) [Maps guns.json, pco Stationary_Browning for team 2, seat (0,0,-0.65)]; the gun's health
    # fell 45 -> 29.5 while he sat there - the rounds hit the gun: ctx.human_pos is the gun position while seated, the seat (his body) is 0.65 m
    # behind it): the player at a map gun's spawner is seen at that gun's seat point, like a native gunner (v50d) [D]
    # s8t332 (FH Iwo 21:21 FACTS [V log]: HUMANSEAT fired 21:24:02-07 and 21:24:48-57 while the player lay prone beside the Type 92s; 'HUMANVEH
    # entered Nambu92Tripod' came only at 21:26:12 and 21:26:34 - the 1.5 m test alone took a man on the ground for a gunner): the player must also
    # crew a vehicle (crew marker 'H') within HUMSEAT_VEH_M of that gun [D]
    hp_ = getattr(ctx, "human_pos", None); hs_ = None; ht_ = getattr(getattr(perc, "hum", None), "team", None)
    hvon_ = HUMSEAT_VEH_ON and VEH_ON   # review s8t332: veh.v is filled only by veh.tick (switch vehicles) - without it the old 1.5 m test alone
    hv_ = next((v_ for v_ in veh.v.values() if "H" in (v_.get("crew") or [])), None) if hvon_ else None
    if hp_ and ht_ in (1, 2) and (hv_ is not None or not hvon_):
        for sp in gunner.map:
            if math.hypot(sp["pos"][0] - hp_[0], sp["pos"][2] - hp_[2]) > 1.5 or abs(sp["pos"][1] - hp_[1]) > 2.0: continue
            if hv_ is not None and (hv_.get("x") is None or math.hypot(hv_["x"] - sp["pos"][0], hv_["z"] - sp["pos"][2]) > HUMSEAT_VEH_M): continue
            by_ = sp.get("byTeam", {}); pco = (by_.get(str(ht_)) or next(iter(by_.values()), {})).get("pco"); seat = (gunner.tpl.get(pco) or {}).get("seat")
            if not seat: break
            fx, fz = sp["fwd"]; rx, rz = fz, -fx
            hs_ = (sp["pos"][0] + rx * seat[0] + fx * seat[2], sp["pos"][1] + seat[1], sp["pos"][2] + rz * seat[0] + fz * seat[2])
            if not getattr(perc, "hum_seat", None): ctx.inc("human_seat_gun"); ctx.log(f"HUMANSEAT the player sits on the {pco} at ({sp['pos'][0]:.1f},{sp['pos'][2]:.1f}) -> seen / aimed at its seat point ({hs_[0]:.1f},{hs_[1]:.1f},{hs_[2]:.1f})")
            break
    perc.hum_seat = (hs_, now) if hs_ else None
    perc.hum_veh = hv_ is not None   # s8t359 review: the player crews a vehicle -> fights against him are 'steady' (fight.mob, weapons.POSTURE_ON)
from brainlib import ammotruck as _atmod, ticketdrive as _td496
ammotruck = None   # s8t496 (rules at brainlib/ammotruck.py)
def gun_tick(now):
    """v50a: every brain bot sitting in a gun it entered with 'use' (B field 29) is run by the gunner; it leaves (E) when the gunner says so."""
    if crew_mod.CREWGAP_ON: crew.rowmem(now)   # s8t369 CREWGAP (rules at crew.CREWGAP_ON): seated rows remembered once per state packet
    for i in [i for i in gunner.st if not ((ctx.bots.get(i) or {}).get("bseat") or veh_gunner(i, ctx.bots.get(i)))]:
        if crew_mod.CREWGAP_ON and i not in ctx.bots and crew.gap_role(i, None, now) == "gunner":   # s8t369 CREWGAP: a row gap <= CREWGAP_S keeps the gunner
            ctx.inc("gun_rowgap_keep"); continue
        gunner.drop(i, "dismounted / gone", now)
    for i in [i for i in vfight.stolen if (ctx.bots.get(i) or {}).get("bseat") != 1]: ctx.log(f"STEAL bot{i} out of the stolen vehicle {vfight.stolen.pop(i)}"); ctx.inc("steal_out")
    for i, t in list(gun_leaving.items()):
        b = ctx.bots.get(i)
        if not b or b.get("bseat") != 1 or now - t[0] > 5.0: gun_leaving.pop(i, None); continue
        if now - t[1] > 1.1: gun_leaving[i] = (t[0], now); ctx.send(f"use {i}"); ctx.inc("gun_leave_resend")
    for i, b in ctx.bots.items():
        if b["kind"] != 2 or b.get("bseat") != 1 or not ab.controlled(i) or i in mg_gun or i in gun_leaving or i in seat_exit: continue
        if i in gunuse.walk: gunuse.mounted(i, now)   # t99c: the main loop skips seated bots before the walker step; review s8t339: mounted() also tells the ledgers
        if wfall_step(i, b, now): continue   # v59z190: the Wasserfall launcher (brainlib/wfall.py), not a gun
        if CREW_ON and VEH_ON:   # v53: a seat in a MOBILE vehicle (driver / artillery gun / passenger) -> crew.py; a vehicle MG seat -> gunner, staying
            try:
                so_ = getattr(crew, "solo", None)   # v59z180: one-man crew seat switch (brainlib/soloswap.py) - a running swap, or a gunner alone going back to drive
                if ammotruck is not None and ammotruck.seat_tick(i, b, now): vg_leave_check(i, None, now); continue   # s8t496 AMMOTRUCK: the crate seat is no gun
                if so_ is not None and so_.check_back(i, b, now): continue
                if crew.handles(i, b):
                    if i in gunner.st and not (b.get("gun") is not None and crew.pax_gunseat(i, b)): gunner.drop(i, "crew seat (crew.py)", now)   # v59z230: a passenger seat with gun fields keeps its gunner state (it fires riding)
                    t_c = time.perf_counter(); crew.step(i, b, now); ctx.inc("crew_us", int((time.perf_counter() - t_c) * 1e6)); continue
                if crew.native_seat(i, b):   # v59c: plane / landing-craft seat (no brain controller): never the gun code's 'no gun fields' E - only a pulled bot gets out
                    if i in gunner.st and now - (getattr(crew.naval, "craft_gun", None) or {}).get(i, -1e9) > 1.0: gunner.drop(i, "native seat class", now)   # s8t55: plane rear / landing-craft gunners keep their gunner state
                    crew.native_tick(i, b, now); continue
            except Exception as e:
                ctx.inc("crew_exc")
                if ctx.stats["crew_exc"] <= 5: import traceback; ctx.log(f"CREW exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-700:])
                continue
        rel_ = gunner.release_check(i, b, now) if i not in vfight.stolen else None   # s8t361 GUNRELEASE (rule at gunner.GUNREL_ON, switch gunrelease): a ship / stationary gun's man obeys a crew exit order (SHIPRELEASE)
        if rel_ and guntrap is not None and i in gunner.st and guntrap.stays(gunner.st[i]): rel_ = None; ctx.inc("guntrap_stay")   # s8t498
        if rel_: gunner.drop(i, rel_, now); ctx.send(f"ctl {i} 0 0 0"); ctx.send(f"use {i}"); gunuse.cool_bot[i] = now + GUN_BOT_COOL_S; gun_leaving[i] = (now, now); continue
        t_g = time.perf_counter(); r = gunner.step(i, b, now); ctx.inc("gun_us", int((time.perf_counter() - t_g) * 1e6))
        if not r and _gumod.ATKGUN_ON and i in gunner.st and i not in vfight.stolen and not (guntrap is not None and guntrap.stays(gunner.st[i])):   # s8t450 ATKGUN (rules at gunuse.ATKGUN_ON)
            try: r = _gun_atk_idle(i, now)
            except Exception as e_: ctx.inc("gun_atk_idle_exc"); (ctx.rn("gun_atk_idle_exc") <= 3) and ctx.log(f"GUNWATCH bleeding-team idle exception bot{i} {e_!r}")
        if not r and i in gunuse.sup_by and i in gunner.st:   # s8t344 verify: a support gunner's idle leave runs every tick (_gun_sup_idle)
            try: r = _gun_sup_idle(i, now)
            except Exception as e_: ctx.inc("gun_sup_idle_exc"); (ctx.rn("gun_sup_idle_exc") <= 3) and ctx.log(f"GUNWATCH support idle exception bot{i} {e_!r}")
        if r and i in vfight.stolen: ctx.inc("gun_stolen_stay"); continue   # v52q: a stolen vehicle is kept (stationary-gun leave reasons do not apply)
        if b.get("gnest") == 1: vg_leave_check(i, r, now)   # s8t52 (FACT s8t51: 0 VGUNLEAVE - bots that boarded with 'use' (bseat 1) run here, not in the vehicle-seat loop; bot34 sat 3 min alone in a Ho-Ha gun)
        if r and b.get("gnest") == 1: ctx.inc("gun_veh_stay"); continue   # v53: a vehicle MG seat a crew bot boarded: stays (as v51a vehicle seats)
        if r and guntrap is not None and guntrap.stays(gunner.st.get(i)): r = None; ctx.inc("guntrap_stay")   # s8t498
        if r and r.startswith(("flanked by", "hit with")): gunuse.contested(i, now)   # s8t506 GUNFLANK
        if r: gunner.drop(i, r, now); ctx.send(f"ctl {i} 0 0 0"); ctx.send(f"use {i}"); gunuse.cool_bot[i] = now + GUN_BOT_COOL_S; gun_leaving[i] = (now, now)
    if guntrap is not None:
        if deathwhy is not None:
            try: deathwhy.tick(now)
            except Exception as e_: ctx.inc("deathwhy_exc"); (ctx.log(f"DEATHWHY exception {e_!r}") if ctx.rn("deathwhy_exc") <= 3 else None)
        try: guntrap.tick(now, gunner.st)
        except Exception as e_: ctx.inc("guntrap_exc"); (ctx.stats["guntrap_exc"] <= 3) and ctx.log(f"GUNTRAP exception {e_!r}")
    for i, b in ctx.bots.items():   # v51a (USER 2026-11-01 tank-top MGs): vehicle gun seats - gunner aims + fires, the bot STAYS in the vehicle
        if not veh_gunner(i, b) or i in gun_leaving or i in seat_exit: continue
        if wfall_step(i, b, now): continue   # v59z190
        if ammotruck is not None:   # s8t496 AMMOTRUCK
            try:
                if ammotruck.seat_tick(i, b, now): vg_leave_check(i, None, now); continue
            except Exception as e_: ctx.inc("atruck_exc"); (ctx.stats["atruck_exc"] <= 3) and ctx.log(f"AMMOTRUCK exception bot{i} {e_!r}")
        if CREW_ON and VEH_ON:   # v59z230 / s8t330: a passenger seat with personal-weapon fields (FH LVT4 seats 4-6, crew.pax_gunseat) -> crew.py's passenger
            try:                 # rules (drop point / combat / stopped at a point); it still fires from the seat (crew.passenger calls the gunner)
                if crew.pax_gunseat(i, b): crew.step(i, b, now); ctx.inc("crew_pax_seat_ticks"); continue
            except Exception as e_:
                ctx.inc("crew_pax_exc")
                if ctx.rn("crew_pax_exc") <= 3: ctx.log(f"CREW pax seat exception bot{i}: {e_!r}")
        rel_ = gunner.release_check(i, b, now) if i not in vfight.stolen else None   # s8t361 GUNRELEASE (rule at gunner.GUNREL_ON, switch gunrelease): out of a ship / stationary gun seat for a crew exit order
        if rel_:
            if i in gunner.st: gunner.drop(i, rel_, now)
            if now - vg_leave.get(i, -1e9) > 1.2: vg_leave[i] = now; ctx.send(f"ctl {i} 0 0 0"); ctx.send(f"use {i}")
            continue
        if i not in gunner.st: ctx.inc("gun_veh_mount"); ctx.log(f"GUNNER bot{i} vehicle seat {b.get('veh')} limits {b.get('glim')} sign {b.get('gsign')} - stays in the vehicle")
        if CREW_ON: b["ray_off"] = crew_mod.RAY_OFF   # v59z135: a vehicle gunner's sight rays start outside the own hull, as the crews' (v53) - they started at the seat inside it [U]
        so_ = getattr(crew, "solo", None) if (CREW_ON and VEH_ON) else None   # v59z180: a gunner alone with nothing to shoot goes back to the driver seat
        try:
            if so_ is not None and so_.check_back(i, b, now): continue
        except Exception as e_: so_.jobs.pop(i, None); ctx.inc("soloswap_exc"); (ctx.stats["soloswap_exc"] <= 3) and ctx.log(f"SOLOSWAP exception bot{i} {e_!r}")
        t_g = time.perf_counter(); r = gunner.step(i, b, now); ctx.inc("gun_us", int((time.perf_counter() - t_g) * 1e6))
        if r: ctx.inc("gun_veh_stay")   # [D] stationary-gun leave reasons (flank / hit / idle) do not apply to a vehicle seat
        vg_leave_check(i, r, now)   # s8t52
def wfall_step(i, b, now):
    """v59z190: True when bot i mans a Wasserfall launcher / flies its rocket and brainlib/wfall.py drove it this tick (its gunner state is dropped)"""
    wf_ = getattr(crew.naval, "wfall", None) if (CREW_ON and VEH_ON and getattr(crew, "naval", None) is not None) else None
    if wf_ is None: return False
    try:
        if not wf_.seat_step(i, b, now): return False
    except Exception as e_:
        ctx.inc("wfall_exc")
        if ctx.rn("wfall_exc") <= 3: ctx.log(f"WFALL exception bot{i} {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-500:])
        return False
    if i in gunner.st: gunner.drop(i, "Wasserfall launcher (wfall.py)", now)
    return True
def vg_leave_check(i, r, now):
    """s8t51/52 (USER s8t50 + s8t51 pics: bots sat idle in a parked half-track): a vehicle gunner leaves (E) when the vehicle has no driver, is
    stopped, and nothing SEEN was in its arc for VG_IDLE_S, or an enemy flanks it outside the arc [D]"""
    W_ = crew.vehicle_of_bot(i) if CREW_ON else None
    je_ = crew.jeep_eject(W_["root"], now) if W_ is not None else None   # v59z133b: under fire = at any speed
    if je_ and ((W_.get("speed") or 0.0) < crew_mod.JEEP_EJECT_V or je_[1].startswith("under fire")) and not crew.veh_wet(W_) and now - vg_leave.get(i, -1e9) > 1.2:   # v59z135: not in the water
        g_ = gunner.st.get(i) or {}
        if now - g_.get("seen_t", -1e9) > 1.5:   # v59z133: jeep dismount - a gunner whose gun has no SEEN target in its arc gets out too; one with a target stays and fires
            vg_leave[i] = now; ctx.send(f"ctl {i} 0 0 0"); ctx.send(f"use {i}"); ctx.inc("gun_veh_jeep_eject")
            if ctx.rn("gun_veh_jeep_eject") <= 40: ctx.log(f"VGUNLEAVE bot{i} leaves the {W_.get('name')} gun seat: jeep dismount ({crew.jeject[W_['root']][1]}), nothing seen in its arc")
            return
        ctx.inc("gun_veh_jeep_stay")
    if W_ is None or crew.driver_of(W_) is not None or (W_.get("speed") or 0.0) >= 0.5 or crew.role(W_) not in ("apc", "jeep", "tank", "td", "arty"): return
    g_ = gunner.st.get(i) or {}; idle_ = now - max(g_.get("seen_t", -1e9), g_.get("t0", now)) > VG_IDLE_S; fl_ = bool(r) and str(r).startswith("flanked")
    if idle_ and not fl_ and VG_SOLO_KEEP and getattr(crew, "solo", None) is not None and (W_.get("crew") or []) == [i] and not W_.get("pcrew") and crew.role(W_) in ("apc", "jeep", "tank", "td") \
            and not crew.veh_wet(W_):   # review [7]: in water check_back never acts - VGUNLEAVE as before
        ctx.inc("gun_veh_leave_solo_keep"); return   # s8t333 (rule at soloswap MORT_ON): alone in it - check_back takes him to the wheel (was: out, back in as driver, swap again)
    if (idle_ or fl_) and now - vg_leave.get(i, -1e9) > 1.2:
        vg_leave[i] = now; ctx.send(f"ctl {i} 0 0 0"); ctx.send(f"use {i}"); ctx.inc("gun_veh_leave")
        if ctx.rn("gun_veh_leave") <= 40: ctx.log(f"VGUNLEAVE bot{i} leaves the {W_.get('name')} gun seat: no driver, stopped, {'flanked - ' + str(r) if fl_ else 'nothing seen to shoot for %.0f s' % VG_IDLE_S}")
VG_IDLE_S = 8.0   # [D] s8t51: a gunner in a driverless stopped vehicle with nothing seen to shoot this long gets out
VG_SOLO_KEEP = _flag("vmortar", True)   # s8t333: ... unless he is alone in it (soloswap check_back moves him to the driver seat)
vg_leave = {}
SEAT_EXIT_HP = 0.02   # v51b (USER 2026-11-01): any bot leaves its vehicle when the vehicle's health is at 1-2 % (B 41 <= 0.02)
seat_exit = {}        # botIdx -> [first try, last E, reason]
seat_exit_bstay = {}  # v59z188: botIdx -> last 'stays in the burning plane' log time
# s8t362 CRAFTCARRY (USER 2026-12-07 Wake / Iwo / Tobruk / Stalingrad test: fix all 4). FACTS [V bf42brain_20261207_190223_prev.log (Iwo) 18:59:09
# 'SEATEXIT bot22 leaves 0x1C4DE4F8 - vehicle health 33.3 % (burning below 34 %) (bseat 1 nest 0)'] + bot18 / bot39 (its nested seats) the same
# second, Lcvp trip 9 in its run ~155 m from the beach at 16 m/s ('FERRY trip 9 lcvp transit -> run after 11.5 s: at the approach point' 18:59:08);
# the men swam under fire ('18:59:11 SWIM bot22 ... under fire (hit by 32)') and died; the craft burned 33.3 -> 16.4 % in 11 s (18:59:20 'SEATEXIT
# bot18 leaves 0x1C4DE4F8 - vehicle health 16.4 %') = ~20 s of burn vs ~10 s to the beach. RULE [D] (brainlib/craftburn.py, full facts there): a
# health bail from a VTLcvp craft out at sea waits while its driver can carry it to its beach (ferry trip route, else the nearest dry cell) before
# it burns out (burn left from the measured HP loss / the data crit_loss, with a margin); the craft's hp / route samples are taken every tick.
# Switch craftcarry (0 = the old rule: every seat leaves at once)
CRAFTCARRY_ON = _flag("craftcarry", True)   # switch craftcarry
seat_exit_craft = []  # s8t362: [brainlib.craftburn.CraftBurn] built on first use
seat_exit_clog = {}   # s8t362: botIdx -> last 'stays in the burning craft' log time
def _seat_exit_craft():
    """s8t362 CRAFTCARRY (rule above): the CraftBurn instance, None when there is no crew module"""
    if not seat_exit_craft:
        if not CREW_ON: return None
        from brainlib.craftburn import CraftBurn as _CB362
        seat_exit_craft.append(_CB362(ctx, crew))
    return seat_exit_craft[0]
def seat_exit_tick(now):
    """v51b (USER 2026-11-01): a brain bot leaves its seat (E) when the vehicle's health is down to SEAT_EXIT_HP, and a vehicle MG gunner
    when its gun is out of ammo (B 42 == 0; -1 = unlimited). E resent every 1.1 s while the reason holds (1 s use cool-down; exits may be
    refused by the game, e.g. hasRestrictedExit [U]); 15 s cap per try."""
    for i, b in ctx.bots.items():
        if b["kind"] != 2 or b.get("veh") in (None, "0x00000000", "0") or not ab.controlled(i): seat_exit.pop(i, None); continue
        hp, am = b.get("vhp"), b.get("gammo")
        # v53y (USER 2026-11-01: tank drivers stayed in burning vehicles about to explode): game data - below criticalDamage HP a vehicle burns and
        # loses hpLostWhileCriticalDamage HP/s until destroyed (tanks 12 of 100-125 HP at 1.5/s = ~8 s; jeeps 6 of 50 at 2/s) -> leave when burning
        ex_ = SEAT_EXIT_HP; v_ = None
        try:
            v_ = crew.vehicle_of_bot(i); vd_ = crew.data(v_) if v_ else {}
            if vd_.get("critical") and vd_.get("hp"): ex_ = max(ex_, vd_["critical"] / vd_["hp"] + 0.005)
            if v_ is not None and v_.get("vtype") == "VTSubmarine": ex_ = -1.0   # v59z62j (USER s8t128: 'Submarine drivers should not get out of their sub when it's
            # about to die. They should fight to the death'; FACT [V s8t128]: bot5 left the Sub7C at 39.6 % ('burning below 50 %') after depth charges, 31 m down)
        except Exception: pass
        if CRAFTCARRY_ON and v_ is not None and v_.get("vtype") == "VTLcvp":   # s8t362 CRAFTCARRY (rule above): the craft's hp / route samples, any health
            try:
                cb_ = _seat_exit_craft()
                if cb_ is not None: cb_.note(v_, hp, now)
            except Exception: ctx.inc("seat_exit_craft_exc")
        why = (f"vehicle health {100 * hp:.1f} % (burning below {100 * ex_:.0f} %)" if hp is not None and hp <= ex_ else
               "gun out of ammo" if am == 0 and veh_gunner(i, b) else None)
        if not why and CREW_ON:   # v59z230 / s8t330: a crew exit order (crew.request_exit - an APC's MG gunners when the point needs men on foot) for a gun seat the crew code does not run
            er_ = crew.exit_req.get(i); go_ = (getattr(crew, "gunout", None) or {}).get(i)   # review s8t330: only apc_gunners_out's orders (crew.gunout), never another module's exit order (naval / air run their own)
            # s8t332 (FH Iwo 21:23 FACT [V replay]: 'CREWEXIT bot29: player BAIL OUT' - bot29 on the LVT4's Browning seat 1 stayed until t 207): the
            # player's own orders (BAIL OUT / ABANDON, crew.request_exit 'player ...' for this vehicle) reach a gun seat too
            pl_ = PAXFIRE_ON and er_ and str(er_[2]).startswith("player ") and (len(er_) < 4 or er_[3] in (None, (v_ or {}).get("root"))) \
                and v_ is not None and crew.role(v_) in ("jeep", "apc", "arty", "tank", "td")   # review s8t332: land vehicles only - plane / ship / craft seats stay with naval._order_exit (its bail height, parachute, pilot rules)
            rcx_ = er_ and str(er_[2]).startswith("roadclear") and (len(er_) < 4 or er_[3] in (None, (v_ or {}).get("root"))) and v_ is not None \
                and crew.role(v_) in ("jeep", "apc", "arty", "tank", "td")   # s8t333: a gunner sent out to drive an empty blocker away (crew.rclear_exit)
            if er_ and (pl_ or rcx_ or (go_ and now - go_[1] < 12.0 and go_[0] == (v_ or {}).get("root"))) and now - er_[0] < 12.0 and b.get("gun") is not None:
                try: run_ = crew.handles(i, b)
                except Exception: run_ = True
                if not run_: why = "crew order: " + str(er_[2])
        if not why: seat_exit.pop(i, None); continue
        if why.startswith("vehicle") and v_ is not None and crew.naval is not None and getattr(crew.naval, "air", None) is not None:
            try: stay_ = crew.naval.air.burn_stay(i, b, v_, now)   # v59z188: a burning plane over the sea is flown toward land first (air.burn_stay)
            except Exception as e: stay_ = None; ctx.inc("seat_exit_burn_exc")
            if stay_:
                seat_exit.pop(i, None); ctx.inc("seat_exit_burn_stay"); bs_ = seat_exit_bstay.get(i)
                if bs_ is None or now - bs_ > 20.0: seat_exit_bstay[i] = now; ctx.log(f"SEATEXIT bot{i} stays in the burning {v_.get('name')} for now: {stay_} ({why})")
                continue
        if CRAFTCARRY_ON and why.startswith("vehicle") and v_ is not None and v_.get("vtype") == "VTLcvp":   # s8t362 CRAFTCARRY (rule above)
            try:
                cb_ = _seat_exit_craft(); cst_ = cb_.stay(i, b, v_, now, hp) if cb_ is not None else None
            except Exception as e:
                cst_ = None; ctx.inc("seat_exit_craft_exc")
                if ctx.rn("seat_exit_craft_exc") <= 3: ctx.log(f"SEATEXIT craft carry exception bot{i} {e!r}")
            if cst_:
                seat_exit.pop(i, None); ctx.inc("seat_exit_craft_stay"); cs_ = seat_exit_clog.get(i)
                if (cs_ is None or now - cs_ > 20.0) and ctx.rn("seat_exit_craft_log") < 60:
                    seat_exit_clog[i] = now; ctx.inc("seat_exit_craft_log"); ctx.log(f"SEATEXIT bot{i} stays in the burning {v_.get('name')} for now: {cst_} ({why})")
                continue
        r = seat_exit.get(i)
        if r is None:
            seat_exit[i] = r = [now, 0.0, why]; ctx.inc("seat_exit_" + ("hp" if why.startswith("vehicle") else "order" if why.startswith("crew order") else "ammo"))
            ctx.log(f"SEATEXIT bot{i} leaves {b.get('veh')} - {why} (bseat {b.get('bseat')} nest {b.get('gnest')})")
            if why.startswith("vehicle") and v_ is not None and getattr(crew, "note_bail", None) is not None: crew.note_bail(v_, now, hp)   # s8t361 BURNHP (rule at crew.BURNHP_ON): no boarding it for a while; never raises
            if i in gunner.st: gunner.drop(i, why, now)
            gun_leaving.pop(i, None); ctx.send(f"ctl {i} 0 0 0")
        if now - r[0] > 15.0: continue
        if now - r[1] > 1.1: r[1] = now; ctx.send(f"use {i}"); ctx.inc("seat_exit_use")
hjump = dict(h=[], pend=None, last=0.0, n=0)   # v51d: human jump probe (USER 2026-11-01: jumps over a small object during a run)
survey_t = [time.time()]; SURVEY_SAVE_S = 300.0   # v59z69 [D]: strip_survey.json also every 5 min (a killed game loses at most that much probing)
HJ_RISE_M, HJ_LAND_DY_M = (0.5, 1.8), 1.5         # v59z69 [D] a learned human jump: rise around the 0.92 m jump [V jr1], landing near the take-off height; v59z72: rise to 1.8 / landing 1.5
# (s8t141 [V HJUMP]: the player's run + jump onto a 0.85-1.3 m obstacle rose +1.38 m - the old 1.3 limit dropped it; 112 jumps seen, 6 learned)
def _hjump_learn(pd, pid=None):
    """v59z69: the local player's jump across a cell that is blocked on the walking map (as loaded) -> a jump link (mover.note_jump).
    s8t370 HJUMPALL: pid = another human player's id (person row) - the same rules, his own on-foot test"""
    hr_ = globals().get("humanrec"); ld = pd.get("ld")
    if NAV is None or hr_ is None: return
    if ld is None: ctx.inc("hjump_skip_no_landing"); return   # never came down within 1.2 s = running uphill / in a vehicle
    if not (HJ_RISE_M[0] <= pd["top"] - pd["y"] <= HJ_RISE_M[1]): ctx.inc("hjump_skip_rise"); return
    if abs(ld[1] - pd["y"]) > HJ_LAND_DY_M: ctx.inc("hjump_skip_landing_dy"); return
    try:
        from brainlib.humanrec import LOCAL_PID as _lp
        if hr_._on_foot(pd["x"], pd["y"], pd["z"], _lp if pid is None else pid) is not True: return
    except Exception: return
    d = math.hypot(ld[0] - pd["x"], ld[2] - pd["z"])
    if not (_mvmod.NOTE_MIN_M <= d <= _mvmod.NOTE_CELLS_M): return
    g0 = survey.grid if survey is not None else getattr(NAV, "grid0", NAV.grid); n = int(d / 0.25) + 1
    for q in range(n + 1):
        k = NAV._k(pd["x"] + (ld[0] - pd["x"]) * q / n, pd["z"] + (ld[2] - pd["z"]) * q / n)
        if k is not None and g0[k]: mover.note_jump(pd["x"], pd["z"], ld[0], ld[2], "human"); return
    ctx.inc("hjump_open_ground")
# s8t370 HJUMPALL (server developer, for_burd/2_DETAIL.md: 'jumps are learned from one player only - intended on a server?'; no, the tracked human was
# the only one with positions before person rows, s8t347): every other human player (person row, ctx.bots index >= 1000) gets the same jump test as
# the tracked human - rise >= 0.12 m within 0.25 s starts it, top / landing over the next 1.2 s, then _hjump_learn with his player id (no ray probe,
# no HJUMP line: those are the tracked human's diagnostics). Switch hjumpall 0 = the tracked human only, as before.
HJUMPALL_ON = _flag("hjumpall", True)
pjump = {}   # person row index -> dict(h=[(t, x, y, z)], pend=None, last=0.0)
def persons_jump_tick(now):
    if not HJUMPALL_ON: return
    seen_ = set()
    for i, b in list(ctx.bots.items()):
        if not b.get("person") or i < _core34.PERSON_ROW0: continue
        seen_.add(i); st = pjump.setdefault(i, dict(h=[], pend=None, last=0.0)); H = st["h"]
        H.append((now, float(b["x"]), float(b["y"]), float(b["z"]))); del H[:-60]
        if len(H) >= 2 and math.hypot(H[-1][1] - H[-2][1], H[-1][3] - H[-2][3]) > 15.0: H[:] = H[-1:]; st["pend"] = None; continue   # respawn / teleport
        pd = st["pend"]
        if pd:
            if now - pd["t"] < 1.2:
                pd["top"] = max(pd["top"], H[-1][2])
                if "ld" not in pd and len(H) >= 2 and H[-1][2] < pd["top"] - 0.1 and H[-1][2] >= H[-2][2] - 0.01: pd["ld"] = (H[-1][1], H[-1][2], H[-1][3])
            else:
                st["pend"] = None; ctx.inc("hjumpall_seen")
                try: _hjump_learn(pd, pid=i - _core34.PERSON_ROW0)
                except Exception as e: ctx.inc("hjumpall_exc"); (ctx.log(f"HJUMPALL learn exception {e!r}") if ctx.stats.get("hjumpall_exc", 0) <= 3 else None)
            continue
        if now - st["last"] < 2.0 or len(H) < 4: continue
        for k in range(len(H) - 2, -1, -1):
            if now - H[k][0] > 0.25: break
            if H[-1][2] - H[k][2] >= 0.12:
                st["pend"] = dict(t=H[k][0], x=H[k][1], y=H[k][2], z=H[k][3], top=H[-1][2]); st["last"] = now; break
    for i in [q for q in pjump if q not in seen_]: pjump.pop(i, None)
def human_jump_tick(now):
    """v51d control for the jump-when-stuck rays: when the HUMAN jumps (y +0.12 m within 0.25 s, jr1 rise 0.92 m), cast the move.py rays from
    the take-off point along the run direction (knee floor+0.4 / 1.2 m, clear floor+JUMP_CLEAR_M / 2.0 m, chest pos+0.3; started 0.5 m
    ahead so the human's own body is not hit) and log them with the rise and the landing height - a real low obstacle seen by the same rays."""
    hp = human.pos
    if not hp: hjump["h"].clear(); return
    H = hjump["h"]; H.append((now, float(hp[0]), float(hp[1]), float(hp[2]))); del H[:-60]
    pd = hjump["pend"]
    if pd:
        if now - pd["t"] < 1.2:
            pd["top"] = max(pd["top"], H[-1][2]); pd["land"] = H[-1][2]; pd["mv"] = math.hypot(H[-1][1] - pd["x"], H[-1][3] - pd["z"])
            if "ld" not in pd and len(H) >= 2 and H[-1][2] < pd["top"] - 0.1 and H[-1][2] >= H[-2][2] - 0.01: pd["ld"] = (H[-1][1], H[-1][2], H[-1][3])   # v59z69: landed = no longer falling after the top
        if pd.get("req") and pd["hd"] is not None:   # v51e (tv3: the rays hit the human's OWN body, vt 0x8EB128, mid-jump): cast only once the human
            a_ = math.radians(pd["hd"]); sx, sz = math.sin(a_), math.cos(a_)   # is >= 0.8 m away from the probed segment (take-off +0.5 .. +2.5 m)
            px, pz = H[-1][1] - pd["x"], H[-1][3] - pd["z"]; along = px * sx + pz * sz; side = abs(px * sz - pz * sx)
            if side >= 0.8 or along >= 3.3 or along <= -0.3: pd["gm"] = ctx.ray_submit(pd.pop("req")); pd["tr"] = now
            elif now - pd["t"] > 8.0: pd.pop("req"); ctx.inc("hjump_noclear")
        if pd.get("gm") and ctx.ray_ready(pd["gm"]): pd["res"] = ctx.ray_take(pd["gm"]); pd["gm"] = None
        if now - pd["t"] >= 1.5 and not pd.get("gm") and not pd.get("req"):
            r = pd.get("res") or {}; hjump["pend"] = None; ctx.inc("hjump_logged")
            try: _hjump_learn(pd)
            except Exception as e: ctx.inc("hjump_learn_exc"); (ctx.log(f"HJUMP learn exception {e!r}") if ctx.stats.get("hjump_learn_exc", 0) <= 3 else None)
            if not pd.get("probe"): return
            ctx.log(f"HJUMP human at ({pd['x']:.1f},{pd['y']:.2f},{pd['z']:.1f}) dir {pd['hd']} rise {pd['top'] - pd['y']:+.2f} m, landed {pd.get('land', H[-1][2]) - pd['y']:+.2f} m (1.2 s), "
                    f"moved {pd.get('mv', 0.0):.1f} m, rays {now - pd['tr'] if pd.get('tr') else -1:.1f} s after | knee {r.get('k')} clear {r.get('c')} chest {r.get('h')}")
        return
    if now - hjump["last"] < 2.0 or len(H) < 4: return   # v59z69: detection goes on after the 20 probed jumps (no rays / log lines then) for the jump links
    for k in range(len(H) - 2, -1, -1):
        if now - H[k][0] > 0.25: break
        if H[-1][2] - H[k][2] >= 0.12:
            k0 = k; t0, x0, y0, z0 = H[k0]
            kb = next((q for q in range(k0, -1, -1) if t0 - H[q][0] >= 0.3), None)
            hd = None; req = {}; probe_ = hjump["n"] < 20
            if probe_ and kb is not None and math.hypot(x0 - H[kb][1], z0 - H[kb][3]) >= 0.3:
                hd = round(math.degrees(math.atan2(x0 - H[kb][1], z0 - H[kb][3])), 1); a_ = math.radians(hd); sx, sz = math.sin(a_), math.cos(a_)
                fl_ = y0 - 1.0; ox, oz = x0 + 0.5 * sx, z0 + 0.5 * sz; bi = next(iter(ctx.bots), 0)
                req = {"k": (bi, (ox, fl_ + 0.4, oz), (1.2 * sx, 0.0, 1.2 * sz)), "c": (bi, (ox, fl_ + _mvmod.JUMP_CLEAR_M, oz), (2.0 * sx, 0.0, 2.0 * sz)),
                       "h": (bi, (ox, y0 + 0.3, oz), (1.7 * sx, 0.0, 1.7 * sz))}
            hjump.update(last=now, n=hjump["n"] + 1, pend=dict(t=now, x=x0, y=y0, z=z0, hd=hd, top=H[-1][2], req=req, gm=None, probe=probe_))
            ctx.inc("hjump_seen"); break
def veh_gunner(i, b):
    """v51a: brain bot in a VEHICLE gun seat (DLL v101: seat PCO under a vehicle part, B 40 = 1, gun fields readable) - not one it entered with 'use'."""
    return bool(b) and VEHGUN and b["kind"] == 2 and b.get("bseat") != 1 and b.get("gnest") == 1 and b.get("gun") is not None and b.get("glim") is not None and ab.controlled(i)
def jump_tick(now):
    """v49z: jump probe - one jump per chosen walker, trace its B-row height for 1.5 s."""
    for i, r in list(jprobe.items()):
        b = ctx.bots.get(i)
        if b is None: jprobe.pop(i); continue
        if r.get("done"): continue
        r["top"] = max(r["top"], b["y"]); r["n"] += 1
        if now - r["t"] > 1.5:
            r["done"] = True; ctx.inc("jump_probe_done")
            ctx.log(f"JUMPT bot{i} at ({r['x0']:.1f},{r['y0']:.2f},{r['z0']:.1f}) terr {r['terr']} pose {r['pose']}: max rise {r['top'] - r['y0']:+.2f} m over {r['n']} ticks, moved {math.hypot(b['x'] - r['x0'], b['z'] - r['z0']):.1f} m, now y {b['y']:.2f}")
    if len(jprobe) >= JUMPPROBE or now - ctx.__dict__.setdefault("jp_t0", now) < 8.0: return
    for i, pl in ctx.plan.items():
        b = ctx.bots.get(i)
        if i in jprobe or not b or pl.get("state") != "OBJ" or b.get("terr") is None or b["y"] - b["terr"] > 1.4 or b.get("pose") != 0 or b.get("seated") != 0: continue
        if i in nav3d.st or pl.get("bwalk"): continue   # (B field 'thr' is a hex word, not a throttle - t98a ValueError)
        jprobe[i] = dict(t=now, x0=b["x"], y0=b["y"], z0=b["z"], terr=round(b["terr"], 2), pose=b.get("pose"), top=b["y"], n=0)
        ctx.send(f"jump {i} 150"); ctx.inc("jump_probe_sent"); break
GOTO_TIMEOUT_S = 240.0   # v47m: agent runs stop at 300 s (g3h/g3j: 'brain 360/420' ended at 5:00)   # v47i (g3f: bot22 reached floor 41.1 after 99 s, ran out of time exploring it)
GOTO_MAX_WALK_M = 200.0   # v47k: rear-area test building (g3h: the Soviet HQ is the front - test bots died in 13 s)
SENSE3D = False   # v47a: phase-1 logging scans + survey off (nav3d scans instead)
LANES = True          # v45a (user 12:31 step 2): spread travelling bots over a main + two flank lanes per point
LANE_KEEP_S = 60.0    # v45b DESIGN: a bot keeps its lane to the same point for this long (fights interrupt travel)
lane_mem = {}         # v45b: bot -> [cp, lane, via, time chosen, via done]
try: OBJ_ON = _sw.raw("objectives").strip() != "0"
except OSError: OBJ_ON = True
CP_ONLY = {}   # v59z41: point -> the only team that can capture it (vehicles.json cp_only_team)
CAPTURABLE = ("German_city_HQ", "Soviet_city_HQ", "Railroads")   # facts: SinglePlayer/ControlPointTemplates.con - team 0, radius 15 (bases unableToChangeTeam)
try:   # v53 (Tobruk): the capturable points come from Maps/<LEVEL>/vehicles.json 'cp_capturable' (tools/vehmap.py: ControlPointTemplates without
    #   unableToChangeTeam 1), matched to the nav file's point names by position (<= 5 m); Stalingrad keeps the tuple above when the file has none
    _vm = json.load(open(os.path.join(HERE, "Maps", LEVEL, "vehicles.json")))
    try:   # s8t347: this round's points, the running mode's templates (brainlib/level.mode_view)
        from brainlib import level as _lv47b; _vm = _lv47b.mode_view(_vm)
    except Exception as e_: ctx.log(f"CPMODE vehicles.json view failed {e_!r}")
    _cc = [n_ for n_, ok_ in (_vm.get("cp_capturable") or {}).items() if ok_]
    if _cc and NAV is not None:
        _cap = []
        for n_ in _cc:
            p_ = _vm["cps"][n_]; k_ = min(NAV.cps, key=lambda q_: math.hypot(NAV.cps[q_][0] - p_[0], NAV.cps[q_][1] - p_[2]))
            if math.hypot(NAV.cps[k_][0] - p_[0], NAV.cps[k_][1] - p_[2]) <= 5.0 and k_ not in _cap: _cap.append(k_)
        if _cap: CAPTURABLE = tuple(_cap)
    if NAV is not None:   # v59z41 (USER s8t75: the beach point 'is a non capturable point so the US can't lose it'; FACT [V Iwo_Jima.rfa
        # SinglePlayer + Conquest ControlPointTemplates.con]: sandBase_Cpoint 'ObjectTemplate.onlyTakeableByTeam 2'): point -> the only team that can take it
        for n_, ot_ in (_vm.get("cp_only_team") or {}).items():
            if not ot_ or n_ not in _vm.get("cps", {}): continue
            p_ = _vm["cps"][n_]; k_ = min(NAV.cps, key=lambda q_: math.hypot(NAV.cps[q_][0] - p_[0], NAV.cps[q_][1] - p_[2]))
            if math.hypot(NAV.cps[k_][0] - p_[0], NAV.cps[k_][1] - p_[2]) <= 5.0: CP_ONLY[k_] = int(ot_)
except (OSError, ValueError, KeyError, TypeError): pass
if globals().get("OBJ_ROUND"): CAPTURABLE = ()   # s8t371 OBJECTIVE MAPS: no point to take (bases only / none) - targets instead (brainlib/objmode.py)
if NAV is not None and any(c_ not in NAV.cps for c_ in CAPTURABLE) and _flag("capguard", True):
    # s8t370 CAPGUARD (server developer, for_burd/2_DETAIL.md: 'A capturable name missing from the walking map no longer stops the brain' - Stalingrad in
    # Conquest: ROUND POINTS dropped the three hand-placed SP points, KeyError 'German_city_HQ' at NAV.cps[CAPTURABLE[0]]): only names the walking map
    # holds; none -> its points without 'base' in the name; none at all -> the game's own AI plays the round (STEPASIDE). Switch capguard 0 = as before.
    _cap0 = CAPTURABLE; CAPTURABLE = tuple(c_ for c_ in CAPTURABLE if c_ in NAV.cps) or tuple(k_ for k_ in NAV.cps if "base" not in k_.lower())
    ctx.log(f"LEVEL {LEVEL}: CAPGUARD capturable points {_cap0} are not all on the walking map {sorted(NAV.cps)} - using {CAPTURABLE}")
    if not CAPTURABLE and globals().get("OBJ_ROUND"): ctx.log(f"LEVEL {LEVEL}: CAPGUARD no capturable point - objective round, the brain plays on (s8t371 objmode)")
    elif not CAPTURABLE and _objmap(): ctx.log(f"LEVEL {LEVEL}: CAPGUARD no capturable point - objective map, no game AI (objnonative)")   # s8t379
    elif not CAPTURABLE:
        _status("no capturable point on the walking map - the brain is not running, the game's own AI plays it", chat="AI brain: no capturable flag in the map data - game AI this round")
        _native_all(True, "no capturable point on the walking map")
        _autobrain_note(f"no capturable point on the walking map ({_cap0}) - brain stopped, native AI this round"); logthread.sync(ctx.logf); _aside_idle("no capturable point on the walking map")
ctx.log(f"LEVEL {LEVEL}: capturable points {CAPTURABLE}" + (f", only takeable by one team {CP_ONLY}" if CP_ONLY else ""))
ctx.cp_only = CP_ONLY
def can_take(cp, t): return CP_ONLY.get(cp) in (None, 0, t)   # v59z41
crew.capturable = set(CAPTURABLE)   # v53: crews attack / defend only points that can change hands
objmode = None   # s8t371 OBJECTIVE MAPS (brainlib/objmode.py): the round's targets -> vehicle rows (veh.extra_rows), ctx.objmode for air / spawnsel
if globals().get("OBJ_ROUND"):
    try:
        from brainlib.objmode import ObjMode as _ObjMode
        objmode = _ObjMode(ctx, veh, OBJ_TARGETS or []); objmode.crew = crew; objmode.map_key = (LEVEL_INFO or {}).get("key")
        objmode.path_fn = lambda ax, az, bx, bz: (NAV.astar_xz(ax, az, bx, bz) if NAV is not None else None)   # s8t398 INTRUDER: only hunters with a walk path
        veh.extra_rows = objmode.rows; ctx.objmode = objmode
        _status(f"objective round - the brain plays it ({len(OBJ_TARGETS or [])} targets)" if OBJ_TARGETS else "objective round - the brain plays it (sink the enemy carrier)")
    except Exception as e_:
        import traceback; ctx.log(f"OBJMODE start failed {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:]); objmode = None
def _cmd_release(m_):
    """the commander / fire teams re-task soldier m_: his plan is dropped - v59z220: not in the middle of a building walk (rules at CLIMB_KEEP)"""
    p_ = ctx.plan.get(m_); bl_ = (p_ or {}).get("bld"); t_ = time.time()
    if CLIMB_KEEP and bl_ and t_ - bl_["t0"] < bl_["tmax"] and not (commander is not None and commander.ordered(m_, t_)):
        p_["bld_redo"] = True; ctx.inc("bld_retask_kept"); return
    release(m_); ctx.plan.pop(m_, None)
_objfield = None   # s8t374 FIELD JOBS (brainlib/objfield.py), made at its first tick
commander = None   # v59z38 (USER 2026-11-07): team commander + squads, phase 1 (brainlib/commander.py); switch commander.txt
if NAV is not None and _flag("commander", True):
    from brainlib.commander import Commander; import brainlib.commander as _cmdmod
    import brainlib.cmdsupport as _cmdsup
    _cmdmod.SQUAD_LOOSE = _flag("squadloose", True)   # v59z72: squads share an objective, not a route / a leader to wait for
    commander = Commander(ctx, hits, health, cps, NAV, perc, veh, crew, ab, human, lambda: CAPTURABLE,
                          lambda m_: _cmd_release(m_), chat_on=_flag("cmdchat", True))
    spawnsel.cmd = commander; commander.spawnsel = spawnsel; ctx.cmd = commander; commander.holds = holds
    if pocket is not None: pocket.spawnsel = spawnsel
    spawnsel.gunuse = gunuse; commander.engineer = engineer if ENG_ON else None   # v59z52: gun spawn jobs; player REPAIRS radio
    commander.medic = medic   # s8t368 MEDICCALL: player MEDIC radio (brainlib/cmdsupport.py)
    if tickets is not None:   # s8t496 TICKETDRIVE (rules at brainlib/ticketdrive.py)
        try:
            from brainlib import level as _lv496
            commander.td = _td496.TicketDrive(ctx, cps, tickets, _td496.read_values(_lv496.CURRENT.get("archives") or [], _lv496.CURRENT.get("mode"), HERE)); ctx.haste_team = hits.team
        except Exception as e_: ctx.log(f"BLEEDMAP not started {e_!r}")
    commander.tk = tickets   # v59z53 live tickets -> commander.bleeding / cmdlearn match score
    if kitsel is not None: kitsel.cmd = commander
    from brainlib.radio import Radio   # v59z42: bot radio messages + the player's radio commands (DLL v103zt)
    radio = Radio(ctx, hits, human) if _flag("radio", True) else None; commander.radio = radio; ctx.radio = radio
    def _cmd_take_cover(i_, th_, now_):   # v59z42: player radio TAKE COVER -> the UNDERFIRE cover reaction (threat = nearest known enemy)
        pl_ = ctx.plan.get(i_)
        if pl_ and pl_.get("state") in ("FIGHT", "UNDERFIRE", "BOARD", "GREN", "VFIGHT", "HEALGO", "REPAIR"): return False
        if pl_: release(i_)
        ctx.plan[i_] = dict(state="UNDERFIRE", t0=now_, last_dg=now_ + 6.0, why="radio TAKE COVER", threat=th_, air=False); ctx.inc("underfire_radio"); return True
    commander.take_cover = _cmd_take_cover   # v59z39: spawn groups for the front geometry; ferry beach choice
    from brainlib.tactics import SquadFM   # v59z47 (USER 2026-11-09): fire and movement / tanks with the squads / stalled attacks - switches squadfm, tankfm, cmdaxes
    commander.fm = SquadFM(commander, fm_on=_flag("squadfm", True), tank_on=_flag("tankfm", True), axes_on=_flag("cmdaxes", True))
    import brainlib.commander as _cmdmod0; _cmdmod0.MEMO_KEEP = _flag("cmdmemo", True); _tacmod0_tp = _flag("tankpush", True); _cmdmod0.ARMOUR_PUSH_ON = _tacmod0_tp   # v59z84 (USER s8t156): infantry follows a tank onto the point it pushes on
    import brainlib.tactics as _tacmod0; _tacmod0.TANK_PUSH = _tacmod0_tp; _tacmod0.FM_RUSH = _flag("fmrush", True)   # v59z78 (USER s8t147): no halts on ground the known enemies see - the squad runs on
    commander.uncap_on = _flag("attack_uncap", True)   # v59z48 (USER s8t91): sieges of points only the enemy can take (Iwo sandBase for the Japanese)
    if _flag("cmdlearn", True):   # v59z48 (USER s8t91): commanders learn per map from every match (Maps/<level>/cmdlearn.json, brainlib/cmdlearn.py)
        try:
            from brainlib.cmdlearn import CmdLearn
            _cl_fp = os.path.join(os.path.dirname(NAV.path), "cmdlearn.json") if getattr(NAV, "path", None) else None
            commander.learn = CmdLearn(ctx, commander, _cl_fp)
        except Exception as e_: ctx.log(f"CMDLEARN start failed {e_!r}"); commander.learn = None
from brainlib.threat import Threat   # v49o threat-aware routes (switch threatroutes.txt)
threat = Threat(ctx, NAV, perc, CAPTURABLE) if NAV is not None and _flag("threatroutes", True) else None
CONCEAL = None   # s8t334: woods for routes / the under-fire reaction (brainlib/conceal.py), lethal mods only
UF_CONCEAL = LETHAL_LONG and _flag("ufconceal", True)
if LETHAL_LONG and NAV is not None and (UF_CONCEAL or _flag("concealroute", True) or _flag("fightwood", True)):
    try:
        from brainlib import conceal as _concealmod, level as _lv34, threat as _threatmod34, perception as _perc34
        _concealmod.DEEP = _flag("wooddeep", True)   # s8t335: denser wood points, thin patches skipped (conceal.DEEP)
        _tc34 = time.time(); CONCEAL = _concealmod.load(NAV, HERE, LEVEL, list(_lv34.CURRENT.get("chain") or []), ctx.log)
        if CONCEAL is not None:
            if threat is not None and _flag("concealroute", True): threat.conceal = CONCEAL; threat.long_r = min(_threatmod34.LONG_R_MAX, float(_perc34.VIS_M))
            ctx.log(f"CONCEAL {LEVEL}: {CONCEAL.n} trees / bushes on the walking map, {CONCEAL.nforest} wood cells of {CONCEAL.cw * CONCEAL.ch} (4 m), routes {threat is not None and threat.conceal is not None} (long-range exposure {threat.long_r if threat is not None else None} m), under fire {UF_CONCEAL}, {time.time() - _tc34:.2f} s")
        else: ctx.log(f"CONCEAL {LEVEL}: no trees known - off")
    except Exception as e_: CONCEAL = None; ctx.log(f"CONCEAL load failed {e_!r}")
try:   # s8t447 VEGSIGHT (rules at perception.VEGSIGHT_ON): foliage of the level blocks sight - every mod (not only the lethal ones above)
    from brainlib import vegsight as _vegmod, perception as _percv
    perc.veg = _vegmod.load(HERE, LEVEL, ctx.log) if _percv.VEGSIGHT_ON else None; perc.veh_list = veh
    if perc.veg is not None: ctx.log(f"VEGSIGHT {LEVEL}: {len(perc.veg.rows)} foliage objects block sight (switch vegsight)")
except Exception as e_: perc.veg = None; ctx.log(f"VEGSIGHT load failed {e_!r}")
# s8t335 FIGHT FROM A WOOD (USER FH Foy 2026-12-03 19:15: 'not utilizing cover whilst advancing/concealment (i.e. the forrests on both sides of the road)';
# FACTS [V r335 analysis B]: far fights in place were the most common fight start (r6 4526 vs 2982 open, 1549 from cover); under danger an open fight knew
# only the 26 m heightmap cover (open_tcover 3148 vs open_nocover 32688 over six rounds) and otherwise zig-zagged toward the objective; all 7 of the user's
# r6 kills at 100 m+ were men 29-44 m from the (985,1063) copse). NOW [D]: an open fight under danger on a target beyond UF_CONCEAL_MIN_M with no terrain
# cover walks (aiming / firing, fight.open_move) to the nearest wood within FIGHT_WOOD_R that does not lie toward the target (conceal.nearest: straight
# walkable line, the densest cell near it, spacing kept) and crouches there; a man already in a wood stays and fights from it. Switch 'fightwood'.
FIGHT_WOOD = LETHAL_LONG and _flag("fightwood", True)
FIGHT_WOOD_R = 40.0
def _wood_free(i, x_, z_, r_):
    """s8t335: no other man there, nor heading for a wood point within r_ (under-fire wood walks, fights going to a wood)"""
    if ctx.crowded(i, x_, z_, r_, False): return False
    return not any(j_ != i and p_.get("cg") and (p_.get("cf") is not None or p_.get("cwood")) and (p_["cg"][0] - x_) ** 2 + (p_["cg"][1] - z_) ** 2 < r_ * r_ for j_, p_ in ctx.plan.items())
def _fight_wood(i, b, t, now):
    """s8t335: fight.push_or_cover's wood hook -> (x, z, metres) or None (rule above)"""
    if not FIGHT_WOOD or CONCEAL is None or t is None: return None
    if math.hypot(t[0] - b["x"], t[2] - b["z"]) <= UF_CONCEAL_MIN_M: return None
    if CONCEAL.wood(b["x"], b["z"]): return (b["x"], b["z"], 0.0)
    fz_ = CONCEAL.nearest(b["x"], b["z"], FIGHT_WOOD_R, t, ok=lambda x_, z_: _wood_free(i, x_, z_, _core34.COVER_SPACING_M))
    if fz_ is None: ctx.inc("open_wood_none_" + str(getattr(CONCEAL, "why", "?"))); return None
    if getattr(CONCEAL, "deeper", None): ctx.inc("open_wood_deeper")
    return (fz_[0], fz_[1], fz_[2])
fighter.wood_fn = _fight_wood
if threat is not None and LVL_DIR:
    _nd = threat.load_deaths(LVL_DIR)
    if any(_nd.values()): ctx.log(f"DEATHMAP exposure cells from replay deaths per team: {_nd}")
if commander is not None and LVL_DIR: commander.load_tactics(LVL_DIR, HERE)
if kitsel is not None and LVL_DIR: kitsel.load_base(LVL_DIR, HERE)
if kitsel is not None: kitsel.load_kitdata(HERE)   # v59z112: which kit has no parachute (the mod's kit files, cached in kits_<mod>.json)
if NAV is not None:   # v59z214 kill zones (brainlib/killzone.py): where the team keeps losing men
    from brainlib.killzone import KillZones
    killz = KillZones(ctx, NAV, hits); killz.on = _flag("killzones", True); killz.threat = threat; lanes.kz = killz; spawnsel.kz = killz
    ctx.kz_losses = killz.losses
    if threat is not None: killz.want = lambda t_: (threat.want(t_) if threat.want is not None else list(CAPTURABLE))
else: killz = None
# v59z226 / s8t326 EXPECTED APPROACH (brainlib/approach.py, switch defcover - USER 2026-12-01: defenders 'stand in the open by the flags ... as opposed to
# taking cover in positions where they anticipated the enemy coming from'): where this round's enemies came at each own point and where its defenders'
# killers stood (+ the learned approach of earlier rounds / the players' routes, the walk in from the enemy's point) -> point holders face it and take
# their cover from that side, spread over the approaches; commander squad positions face it
appr = None
if NAV is not None:
    try:
        from brainlib.approach import Approaches
        appr = Approaches(ctx, NAV, cps, perc, veh=veh, crew=crew, learn=(commander.learn if commander is not None else None), route_fn=holds.route_brg, cmd=commander)
        appr.on = _flag("defcover", True); holds.expect = appr
        if commander is not None: commander.appr = appr
        _apl_ = commander.learn if commander is not None else None
        ctx.log(f"DEFAPP expected approaches {'on' if appr.on else 'off (switch defcover 0)'}" + (f", learned for {sum(len(((_apl_.d.get('teams') or {}).get(str(t_)) or {}).get('appr') or {}) for t_ in (1, 2))} point / team pairs (cmdlearn.json)" if _apl_ is not None else ""))
    except Exception as e_: ctx.log(f"DEFAPP start failed {e_!r}"); appr = None; holds.expect = None
spawnsel.threat = threat   # v59z60: spawn choice by the exposure-weighted route (spawnsel._land)
ctx.on("gldump", lambda d_: ctx.log("GLDUMP " + d_[7:]))
# v59z140 INPUT QUEUE FILL (DLL v104q, USER 2026-11-19 'bots get half the player's speed'): the game applies one queued input per server frame
# and a ZERO input when the queue is empty [V static 0x4B6A30]; the DLL now queues a brain-seated bot's controls on the frames its native AI
# plan queued none. Switch inqfill (default on), inqplanes (default off: planes in a DLL fly mode too); INQSTAT every INQ_EVERY_S = how many
# frames had an input already / were empty (filled) since the last line
INQ_FILL, INQ_PLANES, INQ_EVERY_S = _flag("inqfill", True), _flag("inqplanes", False), 30.0
INQ_FIX = _flag("inqfix", True)   # v59z141 + DLL v104r: the brain's throttle / steer written into the queued input the game applies next (DLL inqFront)
ctx.on("inqstat", lambda d_: ctx.log("INQSTAT " + d_.strip()[8:])); ctx.on("inqfill", lambda d_: None); ctx.on("inqfix", lambda d_: None)
DRV_PROBE = _flag("drvprobe", True)   # v59z182 + DLL v105h: per-frame drive probe for the human's and brain drivers' vehicles (DRVPROBE lines in BF42AI.log)
ctx.on("drvprobe", lambda d_: None)
if crew.naval is not None and _flag("seatswap", True):   # v59z49 (USER s8t93): the player presses 1 in a landing craft -> the bot driver moves over (brainlib/seatswap.py, DLL v103zy hkeys)
    from brainlib.seatswap import SeatSwap; crew.naval.seatswap = SeatSwap(ctx, crew.naval, crew)
if CREW_ON and VEH_ON and _flag("soloswap", True):   # v59z180 (USER 2026-11-24): a one-man crew switches between the driver and the gun seat (brainlib/soloswap.py)
    from brainlib.soloswap import SoloSwap; crew.solo = SoloSwap(ctx, crew, gunner)
    gunuse.solo = crew.solo; ammotruck = _atmod.AmmoTruck(ctx, crew, supply if SUPPLY_ON else None) if _atmod.ON else None; crew.ammo = ammotruck   # s8t496 AMMOTRUCK; s8t368 SOLOSKIP (rule at gunuse SOLOSKIP_ON): a man in a seat swap job is no free man for a gun pick
if threat is not None:
    threat.dead = health.dead
    # v49p (USER 2026-10-31: work on the 5 ms cost): team fields only for the points the team's OBJ bots are walking to
    threat.want = lambda tm: {p_.get("cp") for j_, p_ in ctx.plan.items() if p_.get("state") == "OBJ" and perc._team(j_) == tm}
def _threat_probable(tm, now_):   # v59z62f (USER s8t125 least-exposure routes): enemy-held points + the trusted firing spots of humans on the other team
    out_ = [(NAV.cps[c_][0], NAV.cps[c_][1]) for c_ in CAPTURABLE if c_ in NAV.cps and cps.owned_by(c_) in (1, 2) and cps.owned_by(c_) != tm]
    hr_ = globals().get("humanrec")
    if hr_ is not None and any(h_.get("team") not in (None, tm) for h_ in (getattr(hr_, "H", None) or {}).values()):
        out_ += [(q_[0], q_[1]) for q_ in hr_.trusted_pts()[:4]]
    return out_
if threat is not None: threat.probable = _threat_probable
if LANES and NAV:   # v45a: wall-penalty table (~0.6 s) at start, not mid-game
    # s8t370 OPENKGUARD (server developer: Stalingrad Conquest with builder data - both town flags inside the ruin stalingrad1_m1 whose floor the
    # start-up obstacle rule closes; open_k None -> 'TypeError: array indices must be integers', brain stopped): the first capturable point with an
    # open cell nearby (wider search), else no warm-up; a point with no open cell is logged
    _ok70 = None
    for c_ in CAPTURABLE:
        if c_ not in NAV.cps: continue
        _ok70 = NAV.open_k(*NAV.cps[c_][:2])
        if _ok70 is None:
            try: _ok70 = NAV.open_k(*NAV.cps[c_][:2], 12)
            except TypeError: _ok70 = None
            ctx.log(f"LEVEL {LEVEL}: OPENKGUARD point {c_} has no open walking cell within the normal search" + (" (one within 12 m)" if _ok70 is not None else " nor within 12 m - its area is closed on the walking map (an object's floor?)"))
        if _ok70 is not None: break
    NAV.new_tick()
    if _ok70 is not None: NAV.point_field(_ok70)
if NAV: NAV._build_coarse()   # v53j: per-map block graph at start-up (Tobruk ~2 s, Stalingrad ~0.5 s), never mid-game
if NAV is not None and hasattr(NAV, "clean_start"):   # v58z: point fields rebuilt without the learned bad through-building links (no basins at link starts)
    try: oneway.at_start(NAV, os.path.dirname(NAV.path), ctx.log)   # s8t510 ONEWAY (after every change of the link list, before the tables)
    except Exception as e_: ctx.log(f"ONEWAY start failed {e_!r}")
    try: NAV.clean_start(log=ctx.log)
    except Exception as e_: ctx.log(f"NAVCLEAN start failed {e_!r}")
    try:   # s8t342 START REGRID (rule at brainlib/navauto.py START_REGRID_MIN): cells opened at start that no point field reaches -> every field from the live grid, in slices
        from brainlib.navauto import START_REGRID_MIN as _srm42
        if _flag("startregrid", True) and (getattr(NAV, "start_open_nf", 0) or 0) >= _srm42 and hasattr(NAV, "regrid"):
            NAV.regrid(why=f"{NAV.start_open_nf} cells opened at start with no field route", log=ctx.log); ctx.log(f"NAVREGRID start: {NAV.start_open_nf} cells opened at start reached by no point field - every field rebuilt from the live grid in slices")
    except Exception as e_: ctx.log(f"NAVREGRID start failed {e_!r}")
OBJ_HOLD_S = 20.0      # DESIGN: time a bot stays on a point (capture 3-10 s per the templates) before it moves on
OBJ_STALE_S = 0.6     # v41w DESIGN: an OBJ plan not driven for this long is driven by the end-of-tick sweep
# s8t481 SWEEPSKIP (third soak 2026-12-20; FACTS [V bf42brain_20261220_132852_prev 13:14:29-52 LEASE]: 'bot55 _deckedge_step then
# objective_step/step: mv 1185.5 439.5 400 | mv 1183.4 439.8 1000' (117 in the round) and 'bot6 fight:combat_move then objective_step/step:
# mv ... | ctl 6 1.00 0.000' (324): the deck-edge / under-deck / landing-craft walks and a flanking bot's combat move send their own mv / ctl
# and 'continue' - objective_step never ran, mover.lastdrv stayed old, so the end-of-tick stale sweep (OBJ_STALE_S) drove the same bot again
# in the same loop and the DLL kept the sweep's walk to the objective, not the step back from the deck edge or the move while fighting):
# those paths count as driven this tick (_driven -> obj_stepped, which both sweeps skip) [D]
SWEEPSKIP_ON = _flag("sweepskip", True)
OBJ_HALF_FRESH_S = 0.2   # [D] v59z179: a quiet walker driven this recently may skip every 2nd loop (HALF RATE FOR QUIET WALKERS)
CP_AWARE = True       # v43a: objectives use live CP ownership (brainlib/cps.py); False = v41 behaviour
SPREAD_M = 25.0       # v43a DESIGN: walking-distance penalty per teammate already going to / holding a point
OBJ_REPICK_S = 60.0    # DESIGN: a bot does not return to a point it held within this long
import brainlib.tactics as _tacmod, brainlib.utility as _utilmod   # v59z47
util = None   # v59z47 scored decisions (switch utility): engage vs advance at running / new fights
if _flag("utility", True):
    def _util_goal(i_, b_):
        pl_ = ctx.plan.get(i_) or {}; sl_ = pl_.get("slot")
        if sl_: return math.hypot(sl_[0] - b_["x"], sl_[1] - b_["z"])
        cp_ = pl_.get("cp") or (ctx.__dict__.get("last_obj") or {}).get(i_); c_ = (NAV.cps or {}).get(cp_) if (NAV is not None and cp_) else None
        return math.hypot(c_[0] - b_["x"], c_[1] - b_["z"]) if c_ else None
    util = _utilmod.Utility(ctx, weapons, rounds, health, lambda: commander, _util_goal)
from brainlib.scorecard import Scorecard   # v59z47: SCORE lines every 60 s + SCORECARD at the end (every switch's effect by numbers)
scorecard = Scorecard(ctx, hits, health, perc, veh, crew, cps, lambda: getattr(crew, "vn", None),
                      {k_: _flag(k_, True) for k_ in ("commander", "squadfm", "tankfm", "cmdaxes", "utility", "radio", "kitsel", "attack_uncap", "cmdlearn", "tankmg_inf")})
# v59z54 AB SCHEDULE (USER s8t104: 'make the first 15 games allied brain versus axis default game bots. After that, make it Brain versus Brain. I
# want the allied Brain to ideally beat the game bots and learning tactics before playing against the axis brain'): switch abschedule = '<side> <n>'
# (side allies / axis = the brain's team, n rounds); rounds counted in ab_schedule.json (survives brain / game restarts; a new plan text restarts the
# count; rounds shorter than ABSCHED_MIN_S are not counted). The other team is played by the native AI (DLL v104a 'nativeteam'); every per-bot
# command to it is dropped (core.send bot gate); commander learning scores only brain teams.
ABSCHED_MIN_S, ABSCHED_SEND_S = 180.0, 5.0
absched = {"plan": None, "n": 0, "done": 0, "path": os.path.join(HERE, "ab_schedule.json"), "t_send": 0.0, "t0": time.time()}
try: _abp = (_sw.raw("abschedule") or "").split("#")[0].split()
except OSError: _abp = []
if len(_abp) == 2 and _abp[0].lower() in ("allies", "axis") and _abp[1].isdigit() and int(_abp[1]) > 0:
    absched["plan"] = f"{_abp[0].lower()} {int(_abp[1])}"; absched["n"] = int(_abp[1])
    try:
        _abd = json.load(open(absched["path"]))
        if _abd.get("plan") == absched["plan"]: absched["done"] = int(_abd.get("done", 0))
    except (OSError, ValueError): pass
    ab.set_mode(_abp[0].lower() if absched["done"] < absched["n"] else "both", f"abschedule '{absched['plan']}', {absched['done']} rounds done")
if _objmap() and ab.mode != "both": ab.set_mode("both", "objective map - no team on the game AI (objnonative)")   # s8t379 OBJNONATIVE
def _absched_round(now, last, start):
    if not absched["plan"]: return
    if time.time() - absched["t0"] >= ABSCHED_MIN_S:
        absched["done"] += 1
        try: json.dump({"plan": absched["plan"], "done": absched["done"]}, open(absched["path"], "w"))
        except OSError as e_: ctx.log(f"ABSCHED save failed {e_!r}")
    absched["t0"] = time.time()
    ctx.log(f"ABSCHED round counted {absched['done']}/{absched['n']} ({absched['plan']})")
    if absched["done"] >= absched["n"]: ab.set_mode("both", f"abschedule '{absched['plan']}' done - brain vs brain")
def _on_nativeteam(d):
    v_ = d.split()[1] if len(d.split()) > 1 else "?"
    if v_ != ctx.__dict__.get("_nt_last"): ctx._nt_last = v_; ctx.log(f"ABSCHED DLL nativeteam {v_} (AB mode {ab.mode})")
ctx.on("nativeteam", _on_nativeteam)
def _absched_tick(now):
    if _objmap() and ab.mode != "both": ab.set_mode("both", "objective map - no team on the game AI (objnonative)")   # s8t379 OBJNONATIVE
    ctx.bot_gate = ab.controlled if ab.mode != "both" else None
    if now - absched["t_send"] >= ABSCHED_SEND_S:
        absched["t_send"] = now; ctx.send(f"nativeteam {ab.native_team()}")
roundsum = None   # v59z53f (USER s8t103: overnight runs - per-round summary (rounds.jsonl), learning per round, log rotation into logs/)
if tickets is not None and _flag("roundsum", True):
    try:
        from brainlib.roundsum import RoundSum
        roundsum = RoundSum(ctx, HERE, tickets, cps, NAV, commander, kitsel, scorecard, LEVEL)
    except Exception as e_: ctx.log(f"ROUNDSUM start failed {e_!r}")
humanrec = None   # v59z55 (USER s8t107): every human player per round (DLL v104b 'players'), humans_round.json overwritten each round
if _flag("humanrec", True):
    try:
        from brainlib.humanrec import HumanRec
        humanrec = HumanRec(ctx, HERE, cps, NAV); hits.humanrec = humanrec
        if VEH_ON: humanrec.veh = veh; humanrec.vn = crew.vn; humanrec.crew = crew; crew.hrec = humanrec   # v59z70: human team mates in the crews' own-men checks   # v59z56 human walk learning; v59z57 drives (crew: roles / drivers)
        gren.hrec = humanrec   # v59z70: human team mates in the grenade safety check
        if commander is not None: commander.hrec = humanrec   # v59z57: trusted human firing spots for the defence positions
        if roundsum is not None: roundsum.hrec = humanrec
        if NAV is not None and LVL_DIR and _flag("humanstrat", True):   # v59z86 (USER 2026-11-13): which points the players capture and by which way -> commander priorities, infantry routes, squad lanes
            from brainlib.hstrat import HStrat
            hstrat = HStrat(ctx, LVL_DIR, NAV); humanrec.strat = hstrat
            if commander is not None: commander.hstrat = hstrat; hstrat.cmd = commander   # v59z87: one squad per point takes the players' way
            if threat is not None: threat.strat = hstrat
    except Exception as e_: ctx.log(f"HUMANREC start failed {e_!r}")
from brainlib.crew import PLANE_VTS as _PVTS
def _vclass(root):   # v59z55: shooter vehicle class for kill attribution (hits.py)
    v_ = (veh.v.get(root) or {}) if (root and VEH_ON) else {}; vt_ = v_.get("vtype")
    if not vt_: return None
    if vt_ in _PVTS: return "air"
    if vt_ in ("VTCarrier", "VTDestroyer", "VTBattleship", "VTSubmarine"): return "ship"
    if vt_ in ("VTHeavyTank", "VTLightTank", "VTTankHunter", "VTApc", "VTArmoredCar"): return "armor"
    return "veh"
hits.vtype_of = _vclass
if CREW_ON and getattr(crew, "naval", None) is not None: crew.naval.tk = tickets   # v59z55b ship post release (live tickets)
if tickets is not None: tickets.on_reset.append(_absched_round)   # after the round summary / learning save (they report this round's mode)
ORDER_DIRECT_M = 400.0   # [D] v59z42: a squad under a player order (follow / assist / hold) walks straight to its slot from this far
DEF_DIRECT_M = 80.0   # [D] v59z40: a squad defender this near its squad's defence position walks straight to a slot there (not via the point)
obj_blk = {}   # v59z38: (bot, point) -> time its OBJ route to the point was blocked (the squad pick then uses the old pick for OBJ_REPICK_S)
# v59z203 NO WAY = ANOTHER POINT (USER 2026-11-28 17:49 Omaha quick test + screenshot of two men standing at the bow of the player's beached craft, ramp
# down: 'Bots are still staying in beached landing crafts that they spawn in instead of instantly getting out and moving up the beach'). FACTS [V
# bf42brain.log 17:49-17:54 + replay_20261128-174928, scratchpad rep_lcout.py / rep_lctrack.py / offfield.py / gateroute.py]: bot10 / bot23 spawned
# into the player's Lcvp_Omaha_3, got the exit walk (LCTRAP 17:50:29), 'off the boat' at (942,941) 1-2 s later, then 'LANE ... commandpost main |
# off-field' and stood with no plan until killed at 17:50:41 (the screenshot); 10 of 78 exits ended so. The squad task (commandpost) has NO route from
# the beach at round start: GATES 'coil 86 ... the only way between pieces (coils + standing doors shut)' - side 1 beach / west_bunker, side 9
# commandpost / german_base; the baked route goes through a bunker door link, off while the door stands. objective_pick's NAV.dist still gave a
# distance (open_fin: the nearest cell WITH a route), the walker's threat / static waypoint had none -> 'OBJ: position not on the nav map - dropped'
# and the same pick next tick: obj_offmap 67,414 / obj_start 67,580 / obj_pick_squad 62,187 in 4.8 min (17:00 round: 204,859) - Axis defenders on
# the bluff (bot12 at (909.6,1200) ...) and Allied men off the craft stood all that time.
# RULES [D]: OBJ with no waypoint (threat / static field as before) on the walking map -> that point is NO WAY for this
# bot for OBJ_NOWAY_S: the squad task and the own pick skip it (another point it can walk to, e.g. west_bunker from the beach); OBJNOWAY lines;
# a defender within OBJ_NOWAY_HOLD_M of its OWN point it has no way into holds where it stands (OBJHOLD without a slot, OBJ_HOLD_S)
OBJ_NOWAY_S, OBJ_NOWAY_HOLD_M = 15.0, 100.0
NOWAY_STEP_R = 30   # [D] s8t418: m - a man with no route from where he stands first steps to the nearest cell within this that has one (0 = off)
obj_noway = {}; _fields_ver = [0]   # v59z209: nav.fields_ver seen (NO WAY marks cleared when the fields are rebuilt)
def _noway(i, cp, now): return now - obj_noway.get((i, cp), -1e9) < OBJ_NOWAY_S
obj_held = {}          # (bot, cp) -> time it left that point
obj_hold = {}          # bot -> (cp, hold start)

objnone_t = {}; OBJNONE_RETRY_S = 2.0   # [D] v59z15: a bot with no reachable objective tries again after this long (or 5 m away)
def objective_pick(i, b, now):
    """v43a (live CP ownership, brainlib/cps.py): attack = capturable points NOT owned by the bot's team, score = walking distance +
    SPREAD_M per teammate already travelling to / holding it (DESIGN; user 23:11: bots moved as one pack); if the team owns all of them
    -> defend the nearest own one. Owner or team unknown -> nearest point not held recently (v41 behaviour)."""
    team = hits.team.get(i)
    po_ = (ctx.__dict__.get("para_obj") or {}).get(i)   # v59z58b: a paratrooper's drop point first (air.py PARAOP) until it is ours / PARA_HOLD_S
    if po_ is not None:
        if _noway(i, po_[0], now):   # s8t418 (Hastings 00:53: bot59 landed off the walking field 194 m from Con_Tien - the drop point was forced back every tick, 67 OBJNOWAY in 70 s, he stood still): no way -> the drop point is given up
            ctx.para_obj.pop(i, None); ctx.inc("obj_para_noway")
        elif now < po_[1] and po_[0] in NAV.cps and cps.owned_by(po_[0]) != team:
            d_ = NAV.dist(po_[0], b["x"], b["z"]); c_ = NAV.cps[po_[0]]
            ctx.inc("obj_pick_para"); ctx.__dict__.setdefault("obj_atk", {})[i] = True
            return (d_ if d_ is not None else math.hypot(c_[0] - b["x"], c_[1] - b["z"]), po_[0])
        ctx.para_obj.pop(i, None)
    if commander is not None:   # v59z38: the squad's task point (unless this bot's route to it was blocked recently -> old pick below)
        tc_ = commander.task_for(i, now)
        if tc_ and tc_ in NAV.cps and now - obj_blk.get((i, tc_), -1e9) >= OBJ_REPICK_S and not _noway(i, tc_, now):   # v59z203: not a point it has no way to
            d_ = NAV.dist(tc_, b["x"], b["z"])
            if d_ is not None:
                ctx.inc("obj_pick_squad"); ctx.__dict__.setdefault("obj_atk", {})[i] = commander.is_attack(i)
                return (d_, tc_)
        if tc_: ctx.inc("obj_pick_squad_fallback")
    own = {cp: cps.owned_by(cp) for cp in CAPTURABLE}
    if CP_AWARE and team in (1, 2) and all(v is not None for v in own.values()):
        load = {}
        for j, pj in ctx.plan.items():
            if j != i and pj.get("state") in ("OBJ", "OBJHOLD") and hits.team.get(j) == team: load[pj.get("cp")] = load.get(pj.get("cp"), 0) + 1
        fresh = [cp for cp in CAPTURABLE if now - obj_held.get((i, cp), -1e9) >= OBJ_REPICK_S and not _noway(i, cp, now)]   # v43b (oc3: 56 re-picks of the same; v59z203: no NO WAY point
        attack = [cp for cp in fresh if own[cp] != team and can_take(cp, team)]   # v59z41 + takeable by this team; blocked point - its team's only target; the v41 pick skipped recently held/blocked)
        best = None
        for cp in (attack or fresh or [c_ for c_ in CAPTURABLE if not _noway(i, c_, now)]):
            d = NAV.dist(cp, b["x"], b["z"])
            if d is None: continue
            sc = d + SPREAD_M * load.get(cp, 0)
            if best is None or sc < best[2]: best = (d, cp, sc)
        if best:
            atk = own[best[1]] != team   # v43d: attack = the picked point is not ours (defenders hold, they do not 'leave on capture')
            ctx.inc("obj_pick_attack" if atk else "obj_pick_defend"); ctx.__dict__.setdefault("obj_atk", {})[i] = atk
            return (best[0], best[1])
    best = None
    for cp in CAPTURABLE:
        if now - obj_held.get((i, cp), -1e9) < OBJ_REPICK_S or _noway(i, cp, now): continue
        d = NAV.dist(cp, b["x"], b["z"])
        if d is not None and (best is None or d < best[0]): best = (d, cp)
    return best

def posedbg(i, b, pl, now, what):
    """v41j POSEDBG (b2/b3: travelling bots prone on 54%/34% of OBJ ticks despite 761/491 Lie presses): game pose changes of travelling
    bots, with the time since the brain's last Lie press and the bot's ctlx overrides. Logging only."""
    ph = ctx.__dict__.setdefault("pose_hist", {}); lp = ctx.__dict__.setdefault("lie_press_t", {})
    cur = b.get("pose"); pv = ph.get(i); prev = pv[0] if pv and now - pv[1] < 0.5 else None   # only consecutive OBJ ticks
    if what == "press": lp[i] = now
    t0 = lp.get(i)
    if t0 is not None and now - t0 < 0.6 and ctx.stats.get("pinsent", 0) < 300: ctx.inc("pinsent"); ctx.send(f"pin {i}")   # v41k (DLL v85): input slots during a Lie press
    if (what == "press" or (prev is not None and cur != prev)) and ctx.stats.get("posedbg", 0) < 400:
        ctx.inc("posedbg"); t = lp.get(i)
        ctx.log(f"POSEDBG bot{i} {what} {pl['state'] if pl else None} pose {prev}->{cur} | last Lie press "
                f"{'none' if t is None else '%.2f s ago' % (now - t)} | xs {ctx.__dict__.get('xs', {}).get(i)}")
    if what == "tick" and prev is not None and cur != prev:
        ctx.inc(f"posechg_{prev}{cur}"); t = lp.get(i)
        if cur == 2: ctx.inc("prone_after_press" if t is not None and now - t < 3.0 else "prone_no_press")
    ph[i] = (cur, now)
    if what == "tick":   # v41k: is game pose 2 really prone? cross-tab pose x Run held (slot 13) x measured ground speed, 1 s windows
        sp = ctx.__dict__.setdefault("pose_spd", {}); w0 = sp.get(i)
        if w0 is None or now - w0[0] > 2.0: sp[i] = (now, b["x"], b["z"], cur)
        elif now - w0[0] >= 1.0:
            v = math.hypot(b["x"] - w0[1], b["z"] - w0[2]) / (now - w0[0]); run = (ctx.__dict__.get("xs", {}).get(i) or {}).get(13)
            key = f"pspd_p{w0[3]}{cur}_r{run}"; ctx.inc(key + "_n"); ctx.inc(key + "_cmps", int(v * 100))
            if ctx.stats.get("pspdlog", 0) < 120: ctx.inc("pspdlog"); ctx.log(f"POSEDBG speed bot{i} pose {w0[3]}->{cur} run {run} {v:.2f} m/s")
            sp[i] = (now, b["x"], b["z"], cur)

ctx.on("pin ", lambda d: ctx.log(f"POSEDBG {d.strip()} t={time.time():.2f}"))   # v41k (DLL v85 'pin <k>')
def _dpose(d):   # v41m (DLL v86): 'dpose k set|pending old->new [kick]' / 'dpose k bad'
    p = d.split(); ctx.inc("dpose_" + (p[2] if len(p) > 2 else "?")); ctx.inc("dpose_kick", int("kick" in p))
    if len(p) > 2 and p[2] == "bad":   # v48l: which bots get 'bad' (DLL: no B for the index / B fails the vt check) - logging only
        try: k = int(p[1])
        except ValueError: return
        ctx.inc(f"dposebad_bot{k}"); ctx.__dict__.get("want_pose", {}).pop(k, None)   # v59z26 (offline sim: dpose resent every 0.3 s to dead bots)
        if ctx.stats.get(f"dposebad_bot{k}", 0) <= 3:
            b = ctx.bots.get(k); st = "no B row" if b is None else " ".join(f"{q}={b.get(q)}" for q in ("kind", "sol", "pose", "seated", "dying", "owned"))
            ctx.log(f"DPOSEBAD bot{k} want={(ctx.__dict__.get('want_pose', {}).get(k) or ('?',))[0]} | {st}")
ctx.on("dpose ", _dpose)
_wptf = open(os.path.join(HERE, "bf42wptr.log"), "w")   # v48l (DLL v94): per-frame wp follower samples of nav3d PRE bots, rewritten per run
def _wptr(d):   # 'wptr k from F next N now HEX lost L' + lines 'tick x y z hd cam gun lookX thr idx/n tx tz fwd side flags ev'
    lines = d.splitlines(); p = lines[0].split()
    if len(p) < 10 or p[2] == "none": ctx.inc("wptr_none"); return
    try: k, f0, nxt, lost = int(p[1]), int(p[3]), int(p[5]), int(p[9])
    except ValueError: ctx.inc("wptr_bad"); return
    wq = ctx.__dict__.setdefault("wptr_seq", {}); have = wq.get(k, 0); ts = time.strftime('%H:%M:%S')
    rows = [f"{ts} bot{k} {f0 + j} {l}\n" for j, l in enumerate(lines[1:]) if l.strip() and (f0 + j >= have or f0 < have - 512)]
    wq[k] = nxt; ctx.inc("wptr_samples", len(rows)); ctx.inc("wptr_lost", lost)
    if len(lines) > 1:   # v48m: the DLL's current point (last sample: ... idx/n tx tz ...) for nav3d KEEPDLL
        q = lines[-1].split()
        if len(q) >= 12:
            try: ctx.__dict__.setdefault("wptr_tgt", {})[k] = (float(q[10]), float(q[11]), time.time())
            except ValueError: pass
    if lost: rows.append(f"{ts} bot{k} LOST {lost}\n")
    _wptf.write("".join(rows)); _wptf.flush()
ctx.on("wptr ", _wptr)

roomx = None   # s8t494 ROOMEXIT (brainlib/roomexit.py): out of a closed-off room by its door first
def room_exit(i, b, now, start=False):
    global roomx
    if roomx is None:
        if not NAV3D: return False
        from brainlib.roomexit import RoomExit
        def st_(j): ctx.send(f"ctl {j} 0 0 {CTL_MS}"); mv_stop(j)
        roomx = RoomExit(ctx, NAV, nav3d, lambda j: hits.team.get(j), lambda j, b_, pl_, t_: mover.step(j, b_, pl_, t_), st_)
    if start and not roomx.start(i, b, now): return False
    return roomx.step(i, b, now)
gunuse.roomx = room_exit

blk_exit = {}   # v49y: botIdx -> (time entered, scratch plan) of a blocked-cell building exit run by a non-OBJ state
SIDE_AGL = 2.2   # [D] v59z224: a man lower than this over the terrain walks on the walking map (nav.sides_tick)
BLK_EXIT_S = 10.0   # [D] v49y: give the exit up after this long (then the state's own movement again; nav3d REENTER_S guards re-entry)

def blocked_exit(i, b, now):
    """v49y (USER 2026-10-31: guarding bots and bots moving to fight should use the building exit too - t97o bot8 stuck at the Railroads arcade pillar
    in OBJ, then OBJHOLD, then FMOVE): a bot of any state standing on a building node inside a blocked 2D cell (nav3d.blocked_here) walks out
    through a street door (nav3d exit mode) before its state moves it on the street map. Uses its own scratch plan so the state's target / stuck
    counters stay untouched. Upper-storey bots (window walks, holders at window slots) are NOT taken: only the blocked-cell condition enters.
    -> True while it drives the bot."""
    if not NAV3D or nav3d.pg is None or hits.team.get(i) not in (1, 2): return False
    ex = blk_exit.get(i)
    if ex is None:
        if i in nav3d.st or now - nav3d.left.get(i, -1e9) <= nav3d_mod.REENTER_S or not nav3d.blocked_here(b): return False
        ex = blk_exit[i] = (now, dict(state="BLKEXIT", t0=now, target=None)); ctx.inc("blkexit_start")
        if ctx.stats.get("blkexit_log", 0) < 40: ctx.inc("blkexit_log"); ctx.log(f"bot{i} BLKEXIT {(ctx.plan.get(i) or {}).get('state')} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): blocked street cell -> leave via a street door")
    elif i not in nav3d.st:   # ended elsewhere (another state's nav3d use / leave) -> drop the stale entry
        blk_exit.pop(i, None); return False
    elif not nav3d.active(i, b, now):   # on an open street cell, near the terrain: done
        blk_exit.pop(i, None); ctx.inc("blkexit_done"); return False
    if now - ex[0] > BLK_EXIT_S:
        blk_exit.pop(i, None); nav3d.leave(i, now, "blkexit_to") if i in nav3d.st else None; ctx.inc("blkexit_timeout"); return False
    t3 = nav3d.step(i, b, ex[1], now, hits.team.get(i))
    if t3 == "GROUND": nav3d.leave(i, now, "ground"); blk_exit.pop(i, None); ctx.inc("blkexit_done"); return False
    if t3: ex[1]["target"] = t3; mover.step(i, b, ex[1], now)
    else: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)
    return True

# v59z224 BUILDING RESCUE (USER 2026-12-01 'keep going until you fix everything'). FACTS [V objwalk324.py, 2121 real stuck places of 23 Omaha rounds with today's code and map]: the places still jammed are men inside a
# gun house / a casemate close to its wall, in a blocked or closed-off cell of the walking map, off the building map's nodes (so nav3d never took them): the walking map sends them at the nearest cell it has a route from,
# through the wall ((1106,1534) 24 + 4, (881,1268) 48, (880,1272) 22 lines). A man stuck RES_N times within RES_S / RES_R of one spot, building nodes within PRE_START_M and not up on a floor: out on the building map (start
# node by rays - nav3d _start_node; no free node -> nothing happens), RES_MAX_S at most, not again within RES_COOL_S of it [D]
RES_N, RES_S, RES_R, RES_MAX_S, RES_COOL_S, RES_AGL = 3, 9.0, 1.2, 12.0, 45.0, 2.4
resc = {}; resc_cool = {}
from brainlib import bodyrays   # s8t498 UPFLOOR
from brainlib.roomexit import jams_needed   # s8t509 GUNOUT
# s8t335 (FACT [V r335 analysis C]: the trench bot at the Foy Allied base stood 12 s in every rescue - nav3d answered nothing ('0 scans, 0 segments') - and
# again 45 s later, for the whole round): a rescue whose walker gave no target for RES_IDLE_S (since its last target tick) with the man not moved ends ('idle'); two rescues that moved
# nobody at one spot -> none there for RES_COOL_LONG_S [D]. Switch 'rescidle'.
resc_fail = {}
RES_IDLE_S, RES_COOL_LONG_S = (2.0, 300.0) if _flag("rescidle", True) else (None, None)
# s8t336 LAST OPEN CELL IN EVERY STATE (FACT [V r1-r6 + scratchpad t336 check:village]: the four lamp-post-notch bots at (845.0,1027.5) beside the shed 7 m from
# the axisbase flag got in 5-25 s after spawning by UNDERFIRE cover / FMOVE straight 'mv' moves (no grid, no stuck counting); the last open cell - the hint
# NAV.waypoint uses to answer a blocked start cell from the side the man came from - was set only in OBJ (v43c), so the OBJ walk out picked open_k's
# scan-order tie (843,1027) INSIDE the shed: 'waypoint (843.5,1026.5)' at bearing -124 into the wall, ~10 'blocked ... re-picked' lines per episode, 2.4-9.7 min
# stuck): every man on foot on the ground keeps his last open 2D cell each tick, whatever his state [D]. Switch 'lastopenall' (LASTOPEN_ALL, set at the S8T336 line).
def bld_rescue(i, b, pl, now):
    """-> True while the building walker drives a stuck man out (called by mover.step for every walking state)"""
    r = resc.get(i)
    if r is not None and (r[1] != b.get("sol") or now - r[3] > 1.0): resc.pop(i, None); nav3d.leave(i, now, "rescue_end") if i in nav3d.st else None; r = None   # respawned / another state took over
    if r is None:
        if not NAV3D or nav3d.pg is None or pl.get("wpnav") or pl.get("bld") or i in nav3d.st or i in blk_exit or i in deck_st: return False
        sp_ = mover.__dict__.get("spots", {}).get(i)
        if not sp_ or now - sp_[-1][2] > 2.0: return False
        if sum(1 for q_ in sp_ if now - q_[2] < RES_S and math.hypot(q_[0] - b["x"], q_[1] - b["z"]) < RES_R) < jams_needed(ctx, NAV, nav3d, i, b, now, RES_N): return False   # s8t509 GUNOUT
        c_ = resc_cool.get(i)
        if c_ is not None and now - c_[0] < RES_COOL_S and math.hypot(c_[1] - b["x"], c_[2] - b["z"]) < 3.0: return False
        if b.get("terr") is None or (b["y"] - b["terr"] > RES_AGL and not bodyrays.upstairs(NAV, b)) or hits.team.get(i) not in (1, 2) or b.get("veh") not in (None, "0x00000000", "0"): return False   # s8t498 UPFLOOR
        resc_cool[i] = (now, b["x"], b["z"])
        if nav3d.pg.nearest(b["x"], b["y"] - nav3d_mod.FOOT_UP, b["z"], nav3d_mod.PRE_START_M, 1.2) is None: ctx.inc("rescue_nonode"); return False
        r = resc[i] = [now, b.get("sol"), dict(state="BLKEXIT", t0=now, target=None, up=b["y"] - b["terr"] > RES_AGL), now, b["x"], b["z"], now]; ctx.inc("rescue_start"); ctx.inc("rescue_upstairs", int(r[2]["up"]))   # r[6]: last tick with a walker target
        for k_ in ("jump_run", "jump_push", "jump_try", "jump_y"): pl.pop(k_, None)   # review s8t336: a pit jump's run-up / check is not left to fire or score after the rescue walk
        if ctx.rn("rescue_start") <= 60: ctx.log(f"RESCUE bot{i} {pl.get('state')} stuck at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) agl {b['y'] - b['terr']:.1f} -> out on the building map")
    r[3] = now; kc_ = NAV._k(b["x"], b["z"]); why_ = None
    if now - r[0] > (bodyrays.UP_MAX_S if r[2].get("up") else RES_MAX_S): why_ = "timeout"
    elif math.hypot(b["x"] - r[4], b["z"] - r[5]) > 2.0 and b.get("terr") is not None and b["y"] - b["terr"] < nav3d_mod.GROUND_AGL and kc_ is not None and not NAV.grid[kc_] and nav3d._reach(kc_): why_ = "out"
    t3_ = nav3d.step(i, b, r[2], now, hits.team.get(i)) if why_ is None else None
    if t3_ and t3_ != "GROUND": r[6] = now
    if t3_ == "GROUND": why_ = "ground" if math.hypot(b["x"] - r[4], b["z"] - r[5]) > 1.0 else "noway"
    elif why_ is None and not t3_ and RES_IDLE_S is not None and now - r[6] > RES_IDLE_S and math.hypot(b["x"] - r[4], b["z"] - r[5]) < 0.3: why_ = "idle"   # s8t335 (review: from the last target tick)
    if why_ is not None:
        resc.pop(i, None); nav3d.leave(i, now, "rescue") if i in nav3d.st else None; mv_stop(i); ctx.inc("rescue_" + why_)
        if why_ in ("timeout", "noway", "idle") and RES_COOL_LONG_S is not None and math.hypot(b["x"] - r[4], b["z"] - r[5]) < 1.0:   # s8t335 (rule at RES_IDLE_S)
            f_ = resc_fail.get(i); f_ = (r[4], r[5], f_[2] + 1) if (f_ is not None and math.hypot(f_[0] - r[4], f_[1] - r[5]) < 3.0) else (r[4], r[5], 1); resc_fail[i] = f_
            if f_[2] >= 2: resc_cool[i] = (now + RES_COOL_LONG_S - RES_COOL_S, r[4], r[5]); ctx.inc("rescue_cool_long")
        if ctx.rn("rescue_" + why_) <= 40: ctx.log(f"RESCUE bot{i} {why_} after {now - r[0]:.1f} s at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}), {math.hypot(b['x'] - r[4], b['z'] - r[5]):.1f} m from the spot")
        return False
    if t3_: r[2]["target"] = t3_; mover.step(i, b, r[2], now)
    else: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)
    return True
mover.rescue = bld_rescue
# s8t336 (rule at move.PIT_JUMP, sim s336 note): a building-map node near the man's feet = the building rescue's place (ruins, piles) - no pit jump there
mover.bldnode = lambda b_: bool(NAV3D and nav3d.pg is not None and nav3d.pg.nearest(b_["x"], b_["y"] - nav3d_mod.FOOT_UP, b_["z"], nav3d_mod.PRE_START_M, 1.2) is not None)

# ---- v58 (USER 2026-11-02 s7t23): infantry get out of the way of vehicles; travelling infantry keep spacing (artillery killed 5+ at a time)
YIELD_REQ_S, YIELD_MAX_S, YIELD_WAIT_S = 0.5, 6.0, 2.0   # [D] request valid / side-step time limit / wait at the side for the vehicle to pass
from brainlib.crew import YIELD_CLEAR_M
YIELD_STATES = (None, "OBJ", "OBJHOLD", "HOLD", "WINHOLD", "NOCOVER", "MOVE")   # [D] travelling / waiting bots only (fights keep priority)
SPACE_M = 10.0          # [D] keep this far from the teammate ahead while travelling (artillery splash radius 15 m: Priest / Wespe cannon data)
SPACE_WAIT_MAX_S, SPACE_COOL_S, SPACE_NEAR_CP_M = 3.0, 6.0, 40.0   # [D] longest wait / no wait for this long after one / not near the point
yield_log_t = {}; col_w = {}

def _yield_ok(x0, z0, x1, z1, y=None):
    """the walk (x0,z0)->(x1,z1) stays on open walking-map cells, the end is dry land and not in barbed wire"""
    if NAV is None: return False
    d_ = math.hypot(x1 - x0, z1 - z0); n_ = max(1, int(d_ / 0.5))
    for t_ in range(1, n_ + 1):
        k_ = NAV._k(x0 + (x1 - x0) * t_ / n_, z0 + (z1 - z0) * t_ / n_)
        if k_ is None or NAV.grid[k_]: return False
    if NAV.is_wet(x1, z1): return False
    if legsight.under_line(NAV, x0, z0, x1, z1, y): ctx.inc("lipyield"); return False   # s8t493 LIPYIELD (rules in legsight.py)
    hz_ = getattr(ctx, "hazards", None)
    return not (hz_ and hz_._wire_at(x1, z1))

def yield_pass(now):
    """crew.yield_requests -> a short MOVE beside the corridor (own side first, then on ahead along the vehicle's direction - a bridge has no
    side room - then the far side)"""
    for i_, p_ in list(ctx.plan.items()):
        if p_ and p_.get("yield_") and now - p_["t0"] > YIELD_MAX_S: ctx.plan.pop(i_, None); mv_stop(i_); ctx.inc("veh_yield_timeout")
    yr = ctx.__dict__.get("yreq") or {}
    for j, r in list(yr.items()):
        yr.pop(j, None)
        if now - r[0] > YIELD_REQ_S: continue
        b = ctx.bots.get(j)
        if not b or b.get("kind") != 2 or b.get("veh") not in (None, "0x00000000", "0") or j in ctx.pending or b.get("seated") == 1: continue
        if not ab.controlled(j) or j in mg_gun or j in gunuse.walk or j in climb: continue
        pl = ctx.plan.get(j)
        if (pl or {}).get("state") not in YIELD_STATES or (pl and (pl.get("yield_") or pl.get("swim_exit"))): continue
        _, vx, vz, fx, fz, hw, lat, vname = r; out_ = hw + YIELD_CLEAR_M + 0.5
        if deckrun.same_way(j, fx, fz, NAV): ctx.inc("deckrun_noyield"); continue   # s8t486 DECKRUN: he runs on ahead of it
        if deckrun.past(j, b, r, NAV, _yield_ok, now): ctx.inc("deckrun_past"); continue   # ... and past one that comes at him
        sg = 1.0 if lat >= 0 else -1.0; tgt = None; how = None
        for k_, (ux, uz, d_) in enumerate(((fz * sg, -fx * sg, out_ - abs(lat)), (fx, fz, 10.0), (fx, fz, 6.0), (-fz * sg, fx * sg, out_ + abs(lat)))):
            for ex_ in (0.0, 1.5):
                px, pz = b["x"] + ux * max(1.0, d_ + ex_), b["z"] + uz * max(1.0, d_ + ex_)
                if _yield_ok(b["x"], b["z"], px, pz, b.get("y")): tgt = (px, pz); how = ("side", "ahead", "ahead", "far side")[k_]; break
            if tgt: break
        if tgt is None: ctx.inc("veh_yield_noroom"); continue
        ctx.plan[j] = dict(state="MOVE", target=tgt, t0=now, why=f"out of the way of {vname} ({how})", yield_=True); ctx.inc("veh_yield"); ctx.inc("veh_yield_" + how.replace(" ", "_"))
        if now - yield_log_t.get(j, -1e9) > 10.0 and ctx.stats.get("veh_yield_log", 0) < 120:
            yield_log_t[j] = now; ctx.inc("veh_yield_log")
            ctx.log(f"YIELD bot{j} ({(pl or {}).get('state')}) at ({b['x']:.1f},{b['z']:.1f}) {lat:+.1f} m off the path of {vname} at ({vx:.1f},{vz:.1f}) -> {how} ({tgt[0]:.1f},{tgt[1]:.1f})")

SPACE_ENEMY_M = 60.0    # [D] v58d
# v58s (USER 2026-11-02 s7t41 screenshot: six Axis bots walked down the middle of the road in a column, none round the rock on the right or by
# the trees on the left - artillery / grenades / flanks punish it). FACTS s7t41: the lane choice itself was spread (after the field-pending retries
# ~49 left / 49 right / 52 main), but travelling OBJ bots had a teammate within 5 m in 27 % and within 10 m in 50 % of the SPACE samples: every
# bot to the same point follows the same lowest-cost descent (the road), and col_wait only made the bot behind WAIT -> a file on one line.
# [D] LATERAL SLOTS: each travelling OBJ bot gets a slot (0, -1, +1, -2, +2: the least-used among same-team bots to the same point); its waypoint
# is shifted SPREAD_LAT_M x slot to the side of the travel direction when the shifted cell is open, the straight line keeps body clearance and the
# point field costs at most SPREAD_EXTRA_FRAC x offset + SPREAD_EXTRA_ADD_M more (else half the offset, else the route itself); not within the
# point's radius + SPREAD_NEAR_CP_M (the hold slots spread arrivals there). col_wait only waits behind a teammate in the SAME slot.
SPREAD_SLOTS = (0, -1, 1, -2, 2); SPREAD_LAT_M = 10.0; SPREAD_NEAR_CP_M = 10.0; SPREAD_EXTRA_FRAC, SPREAD_EXTRA_ADD_M = 0.5, 5.0
# v58v (USER 2026-11-02 s7t44: spacing works, but bots leaving the spawn run back and forth to keep their spacing). FACTS (bf42runs.log): obj_arrived
# 76 (v58r, no slots) -> 118 / 108 (v58s / v58t), col_wait ticks 8978 -> 2962 / 1835 = more arrivals, far less waiting; 39 % of the shifted
# waypoints used the MIRROR side (own side failed) - a side that passes one tick and fails the next moves the target 2 x 10-20 m across the route
# [U: per-tick targets are not logged]. [D]: the side in use is kept until it has failed SPREAD_SIDE_HOLD_S; no lateral shift in the first
# SPREAD_START_M of a plan's travel (bots leave the spawn / a point in a stream, then fan out).
SPREAD_SIDE_HOLD_S, SPREAD_START_M = 2.0, 40.0
# s8t369 SPREADFIX (USER 2026-12-08 Wake test 13:34, 'Yes, fix all.'). FACTS [V bf42brain.log]: 92 CIRCLE lines; 'CIRCLE bot43 t2 +1641 deg in 12 s, walked 66 m
# within 2.6 m of (1399.5,877.8) | plan OBJ ... target (1399.4,867.5) 10.1 m, 52 different targets' 13:41:52 (bot34 / bot46 the same at (1244-1249,1187)).
# [V code spread_wp] the slot offset SPREAD_LAT_M runs perpendicular to the bot -> waypoint line, which turns as he walks round the waypoint; the waypoint
# is dropped only within HUNT_WP_M 2 m, so he orbits it 2-3 m out chasing a point 10 m to his side. RULE [D] (switch spreadfix): a flank-path waypoint
# with a next one is shifted perpendicular to the path leg (waypoint -> next, fixed - not the bot's line) and is dropped once he (in a side slot) is within SPREAD_LAT_M +
# HUNT_WP_M of it, past it along that leg, the next point in a clear line (NAV._clear); a waypoint with no next point (field / route waypoints) is not shifted while the bot is closer than
# SPREAD_MIN_M to it (he walks onto it). Counters obj_spread_near / obj_spread_leg / obj_spread_passed. 0 = as before.
SPREADFIX_ON = _flag("spreadfix", True)
SPREAD_MIN_M, SPREAD_PASS_M = 10.0, 1.5
SPREAD_LEG_M = 4.0 if _flag("spreadleg", True) else 1.0   # s8t494 SPREADLEG [D]: a next leg shorter than this gives no side direction (1 m long at the end of a LEGSIGHT stretch: the slot lay 7 m back)
# s8t473 SPREADPASS (USER 2026-12-19 'Please Fix' - bot16 circling at the first bridge's north end). FACTS [V bf42brain.log 20:17:14-24 + replay
# pid 238 176-195 s]: 'SPACEPAIR bot16 ... lane right slot -1 leg vpath', then 'CIRCLE bot16 +575 deg in 12 s, walked 38 m within 4.1 m of
# (1197.7,470.6) ... target (1199.5,474.5) 7.1 m, 3 different targets ... first [(1199.5,474.5), (1146.5,534.5), ...]' on open ground at
# 27.7-28.3 m. [V code] the vpath waypoint is passed only with the NEXT point (1146.5,534.5) in a clear straight line - 80 m over the bank
# top, never - and spread_wp re-picks full / half / mirror / no shift every tick by a clear line from where he stands, so the target flipped
# round him. RULE [D]: the shifted point is kept for its waypoint (SPREAD_KEEP_S at most); 'next point in clear sight' = the first
# SPREAD_SIGHT_M of the next leg; at his shifted point with the next leg still out of sight (the bridge landing: blocked cells both sides)
# he walks to the waypoint itself, where the planner's leg starts (obj_spread_back). Switch spreadpass.
SPREADPASS_ON = _flag("spreadpass", True)
SPREAD_SIGHT_M, SPREAD_KEEP_S = 12.0, 20.0
def _leg_clear(b, vp):
    """s8t473 SPREADPASS: the next leg vp[0] -> vp[1] can be started from here (its first SPREAD_SIGHT_M in clear sight)"""
    if NAV._clear(b["x"], b["z"], vp[1][0], vp[1][1]): return True
    if not SPREADPASS_ON: return False
    L = math.hypot(vp[1][0] - vp[0][0], vp[1][1] - vp[0][1]) or 1.0; f_ = min(1.0, SPREAD_SIGHT_M / L)
    return NAV._clear(b["x"], b["z"], vp[0][0] + (vp[1][0] - vp[0][0]) * f_, vp[0][1] + (vp[1][1] - vp[0][1]) * f_)   # s8t369 review: SPREAD_PASS_M = a side-slot man this near his shifted point / this far before the waypoint along the leg has passed it
SLOT_NEAR_M, SLOT_CLASH_M, SLOT_RECHECK_S = 40.0, 15.0, 5.0   # [D] v58y: slot counting radius / same-slot clash distance / re-check period
spawn_pos = {}   # v58w: bot -> (soldier object, x, z) at its first OBJ tick after a (re)spawn

def lat_slot(i, pl):
    """v58s: the bot's lateral slot for this OBJ plan (kept in the plan). v58y (USER 2026-11-02 s7t46 screenshot: Allies still clumped down the middle
    road; FACT s7t46 SPACEPAIR: the commonest < 5 m pair = two bots in the SAME slot heading to DIFFERENT points - slots were counted per point):
    slots are counted among same-team OBJ bots within SLOT_NEAR_M (any point); re-checked every SLOT_RECHECK_S, changed only when a bot within
    SLOT_CLASH_M holds the same slot"""
    b_ = ctx.bots.get(i); now_ = time.time()
    if "lat" in pl and (now_ - pl.get("lat_t", 0.0) < SLOT_RECHECK_S or b_ is None): return pl["lat"]
    pl["lat_t"] = now_
    if b_ is None: pl.setdefault("lat", 0); return pl["lat"]
    t_ = hits.team.get(i); use = {s_: 0 for s_ in SPREAD_SLOTS}; clash = False
    for j, pj in ctx.plan.items():
        if j == i or not pj or pj.get("state") != "OBJ" or hits.team.get(j) != t_ or pj.get("lat") not in use: continue
        bj = ctx.bots.get(j)
        if not bj or bj.get("x") is None: continue
        d_ = math.hypot(bj["x"] - b_["x"], bj["z"] - b_["z"])
        if d_ > SLOT_NEAR_M: continue
        use[pj["lat"]] += 1
        if "lat" in pl and pj["lat"] == pl["lat"] and d_ < SLOT_CLASH_M: clash = True
    if "lat" in pl and not clash: return pl["lat"]
    new_ = min(SPREAD_SLOTS, key=lambda s_: (use[s_], SPREAD_SLOTS.index(s_)))
    if "lat" in pl and new_ != pl["lat"]: ctx.inc("obj_slot_change"); pl.pop("lat_use", None); pl.pop("lat_fail", None)
    pl["lat"] = new_; return new_

def spread_wp(i, b, pl, w, nxt=None):
    """v58s: waypoint w (x, z, ...) shifted to the bot's lateral slot -> (x, z). s8t369 SPREADFIX (rules at SPREADFIX_ON): nxt = the path's next point"""
    try:
        cp = NAV.cps.get(pl.get("cp")); f = NAV.field.get(pl.get("cp"))
        if cp is None or f is None or math.hypot(cp[0] - b["x"], cp[1] - b["z"]) < cp[2] + SPREAD_NEAR_CP_M: return (w[0], w[1])
        sl = lat_slot(i, pl)
        if not sl: return (w[0], w[1])
        sp_ = spawn_pos.get(i)   # v58w: where the bot SPAWNED (soldier object changed) - v58v used the plan start, and OBJ plans restart after every fight
        if sp_ is None or sp_[0] != b.get("sol"): sp_ = spawn_pos[i] = (b.get("sol"), b["x"], b["z"])   #   (s7t45: obj_spread_start 33770, close5 26 % -> 40 %)
        if math.hypot(b["x"] - sp_[1], b["z"] - sp_[2]) < SPREAD_START_M: ctx.inc("obj_spread_start"); return (w[0], w[1])
        dx, dz = w[0] - b["x"], w[1] - b["z"]; n = math.hypot(dx, dz)
        kw = NAV._k(w[0], w[1])
        if n < 2.0 or kw is None or f[kw] == 65535: return (w[0], w[1])
        px, pz = dz / n, -dx / n
        if SPREADFIX_ON:   # s8t369 SPREADFIX: the offset from the path leg (fixed), else none near the waypoint
            nl_ = math.hypot(nxt[0] - w[0], nxt[1] - w[1]) if nxt is not None else 0.0
            if nl_ >= SPREAD_LEG_M: px, pz = (nxt[1] - w[1]) / nl_, -(nxt[0] - w[0]) / nl_; ctx.inc("obj_spread_leg")
            elif n < SPREAD_MIN_M: ctx.inc("obj_spread_near"); return (w[0], w[1])
        use_ = pl.get("lat_use", sl); now_ = time.time()   # v58v: the side in use first; switch only after it failed SPREAD_SIDE_HOLD_S
        order_ = ((use_, 1.0), (use_, 0.5)) if now_ - pl.get("lat_fail", now_) < SPREAD_SIDE_HOLD_S or pl.get("lat_fail") is None else ((use_, 1.0), (use_, 0.5), (-use_, 1.0), (-use_, 0.5))
        for s2, fr in order_:   # own side first, then the mirror side (a hillside road has one open side)
            off = SPREAD_LAT_M * s2 * fr; cx, cz = w[0] + px * off, w[1] + pz * off; kc = NAV._k(cx, cz)
            if kc is None or NAV.grid[kc] or f[kc] == 65535 or f[kc] - f[kw] > 10.0 * (SPREAD_EXTRA_FRAC * abs(off) + SPREAD_EXTRA_ADD_M) or NAV.is_wet(cx, cz): continue
            if not NAV._clear(b["x"], b["z"], cx, cz): continue
            ctx.inc(("obj_spread_full" if fr == 1.0 else "obj_spread_half") + ("" if s2 == sl else "_mirror"))
            if s2 == use_: pl.pop("lat_fail", None)
            else: pl["lat_use"] = s2; pl.pop("lat_fail", None); ctx.inc("obj_spread_flip")
            return (cx, cz)
        pl.setdefault("lat_fail", now_); ctx.inc("obj_spread_none")
    except Exception: ctx.inc("obj_spread_exc")
    return (w[0], w[1])
STILL_S, STILL_M = 20.0, 1.0   # [D] v58d diagnostic: an on-foot brain bot that moved < STILL_M in STILL_S
WD_LINK_M = 3.0   # [D] v58e watchdog: building links starting this close to a stalled traveller are disabled for the round
still_pos = {}; space_t = [0.0]; still_sat = set()
from brainlib import gunclock   # s8t510
from brainlib.geostep import tables as geostep_tables   # s8t510
PACE_S, PACE_M = 45.0, 6.0; pace_pos = {}   # s8t509 OWNFLOOR: the watchdog also takes a traveller who has not left a circle of PACE_M in PACE_S
circ_tr = {}   # v59z159: bot -> recent (t, x, z, hd, target) samples for the CIRCLE diagnostic
CIRC_DT, CIRC_WIN_S, CIRC_TURN_DEG, CIRC_R_M, CIRC_PATH_M, CIRC_LOG_S = 0.2, 12.0, 540.0, 6.0, 8.0, 20.0   # [D] v59z159: sample step / window / total turn / max radius / min walked / per-bot log gap

def still_watchdog(i, b, pl, now, dt):
    """v58e (USER 2026-11-02: fix bots that are seemingly not being run by the brain; a bot sitting somewhere for a strategic purpose is fine).
    s7t26 FACT: bot41 stood 90+ s on an OBJ plan at (570.4,359.7) - three building links (49, 17, 50) from the same door each failed after 8 s
    ('wall 0.42 m ahead'), with 20-30 s of silent standing between the tries. Rule [D]: a travelling bot (OBJ plan at least STILL_S old, or no
    plan) that moved < STILL_M for STILL_S with no enemy seen within SPACE_ENEMY_M -> leave 3D navigation, disable every building link that
    starts within WD_LINK_M, re-pick the objective (the obj_blocked path). Holds, window spots, fights, boarding, guns are not touched."""
    st_ = pl.get("state")
    if st_ not in ("OBJ", None) or (st_ == "OBJ" and now - pl.get("t0", now) < STILL_S): return
    if st_ is None and not gunclock.planless(i, now, STILL_S): ctx.inc("gunclock_plan"); return   # s8t510: his hold / fight has just ended
    if i in ctx.pending or i in gunuse.walk or i in mg_gun or i in ctx.__dict__.get("seated", {}) or b.get("seated") == 1 or b.get("bseat") == 1: return
    sv_ = perc.seen.get(i)
    if sv_ is not None and now - sv_[1] < 2.0:
        o_ = perc._obj(sv_[0])
        if o_ is None or math.hypot(o_["x"] - b["x"], o_["z"] - b["z"]) < SPACE_ENEMY_M: return
    nl = 0
    if NAV is not None:
        for li_, L_ in enumerate(NAV.links):
            for c_ in (L_[0], L_[1]):
                if math.hypot(NAV.x0 + c_ % NAV.w + 0.5 - b["x"], NAV.z0 + c_ // NAV.w + 0.5 - b["z"]) < WD_LINK_M and li_ not in NAV.link_bad: NAV.link_bad.add(li_); NAV.__dict__.setdefault("wd_links", set()).add(li_); nl += 1; break   # s8t509 wd_links: not learned (navauto.save_bld)
    try: nav3d.leave(i, now, "watchdog")
    except Exception: pass
    if pl.get("cp"): obj_held[(i, pl["cp"])] = now
    release(i); ctx.plan.pop(i, None); ctx.inc("still_watchdog")
    ctx.log(f"WATCHDOG bot{i} t{hits.team.get(i)} still {dt:.0f} s at ({b['x']:.1f},{b['z']:.1f}) plan {st_} {pl.get('cp')} -> re-picked, {nl} building links near it disabled")

def circle_watch(i, b, now):
    """v59z159 diagnostic (USER 2026-11-22 quick test: 'Bot infantry still run in tight feedback loop circles', pic of an Axis soldier on open
    ground. FACT [V bf42wptr.log]: the per-frame trace covers only bots on the 3D route follower (bot53 cycled 2-4 points at the stone bridge's
    west end, 12 s, -731 deg in a 9 x 12 m box, 4 N3FALL); on-foot bots on 2D routes leave no position trace, so a circle on open ground
    cannot be checked from the log): an on-foot controlled bot whose heading turned >= CIRC_TURN_DEG in total within CIRC_WIN_S while it
    walked >= CIRC_PATH_M inside CIRC_R_M of its mean position -> one CIRCLE line (plan, why, target and how often it changed, route points,
    route follower in use, stuck / unstick state); one per bot per CIRC_LOG_S, 150 lines at most; counter circle_seen"""
    tr = circ_tr.setdefault(i, [])
    if tr and now - tr[-1][0] < CIRC_DT: return
    pl = ctx.plan.get(i) or {}; tg = pl.get("target")
    hd = b.get("hd")
    if hd is None: return
    tr.append((now, b["x"], b["z"], hd, (round(tg[0], 1), round(tg[1], 1)) if tg else None))
    while tr and now - tr[0][0] > CIRC_WIN_S: tr.pop(0)
    if len(tr) < 10 or now - pl.get("circ_log", -1e9) < CIRC_LOG_S: return
    turn = sum(((q[3] - p[3] + 180.0) % 360.0) - 180.0 for p, q in zip(tr, tr[1:]))
    if abs(turn) < CIRC_TURN_DEG: return
    walked = sum(math.hypot(q[1] - p[1], q[2] - p[2]) for p, q in zip(tr, tr[1:]))
    if walked < CIRC_PATH_M: return
    cx = sum(q[1] for q in tr) / len(tr); cz = sum(q[2] for q in tr) / len(tr); rad = max(math.hypot(q[1] - cx, q[2] - cz) for q in tr)
    if rad > CIRC_R_M: return
    pl["circ_log"] = now; ctx.inc("circle_seen")
    if ctx.stats.get("circle_seen", 0) > 150: return
    tgs = [q[4] for q in tr if q[4] is not None]; ntg = len(set(tgs))
    wp = pl.get("wp_pts") or pl.get("wp2d_pts") or []
    d_ = math.hypot(tg[0] - b["x"], tg[1] - b["z"]) if tg else -1.0
    ctx.log(f"CIRCLE bot{i} t{hits.team.get(i)} {turn:+.0f} deg in {tr[-1][0] - tr[0][0]:.0f} s, walked {walked:.0f} m within {rad:.1f} m of ({cx:.1f},{cz:.1f}) | plan {pl.get('state')} ({str(pl.get('why'))[:40]}) cp {pl.get('cp')} "
            f"| target {tg if tg is None else '(%.1f,%.1f)' % (tg[0], tg[1])} {d_:.1f} m, {ntg} different targets in the window | route {'3D (nav3d wp follower)' if pl.get('wpnav') else ('3D (nav3d mv)' if pl.get('mvnav') else ('2D wp follower' if pl.get('wp2d_pts') else '2D turn+throttle'))} "
            f"{len(wp)} pts first {[(round(q[0], 1), round(q[1], 1)) for q in wp[:4]]} | unstick {bool(pl.get('unstick'))} jump {bool(pl.get('jump_push') or pl.get('jump_run'))} "
            f"pose {b.get('pose')} mean speed {walked / max(0.1, tr[-1][0] - tr[0][0]):.1f} m/s")

def space_still_pass(now):
    """v58d diagnostics (USER 2026-11-02 s7t25: 'spacing didn't seem to work'; a German bot stood motionless in the street, did not fire and was
    not fired upon). SPACE every 10 s: travelling OBJ bots (> SPACE_NEAR_CP_M outside their point) with a teammate within 5 m / 10 m.
    STILL: a controlled on-foot bot that moved < STILL_M for STILL_S -> one line with everything that decides what drives it."""
    on = [(i, b) for i, b in ctx.bots.items() if b.get("kind") == 2 and b.get("x") is not None and b.get("veh") in (None, "0x00000000", "0") and ab.controlled(i) and i not in climb]
    if mover is not None: climbout.watch(mover, now); climbout.judge(mover, now); geostep_tables(mover, now)   # s8t510 CLIMBOUT
    gunclock.note(ctx.plan, now); n_gc = gunclock.fresh((still_pos, pace_pos), on, ctx.__dict__.get("seated", {}), still_sat)   # s8t510 GUNCLOCK
    if n_gc: ctx.inc("gunclock", n_gc)
    for i, b in on:
        circle_watch(i, b, now)
        r = pace_pos.get(i); pl = ctx.plan.get(i)
        if r is None or not pl or pl.get("state") != "OBJ" or getattr(ctx, "frozen", False) or math.hypot(b["x"] - r[1], b["z"] - r[2]) > PACE_M: pace_pos[i] = [now, b["x"], b["z"]]
        elif own_floor is not None and now - r[0] > PACE_S: pace_pos[i] = [now, b["x"], b["z"]]; ctx.inc("still_paced"); still_watchdog(i, b, pl, now, now - r[0])
        r = still_pos.get(i)
        if r is None or math.hypot(b["x"] - r[1], b["z"] - r[2]) > STILL_M: still_pos[i] = [now, b["x"], b["z"], 0.0]; continue
        if getattr(ctx, "frozen", False): r[0] = now; continue   # s8t338 (rules at brainlib/freeze.py): the world stands still (pause / quit) - nothing counted (no STILL / WATCHDOG, no links disabled)
        if now - r[0] > STILL_S and now - r[3] > 30.0:
            r[3] = now; pl = ctx.plan.get(i) or {}; ctx.inc("still_20s")
            still_watchdog(i, b, pl, now, now - r[0])
            if ctx.rn("still_log") < 100:
                ctx.inc("still_log"); sv_ = perc.seen.get(i)
                ctx.log(f"STILL bot{i} t{hits.team.get(i)} {now - r[0]:.0f} s at ({b['x']:.1f},{b['z']:.1f}) y {b.get('y', 0):.1f} terr {b.get('terr')} plan {pl.get('state')} ({str(pl.get('why'))[:40]}) pose {b.get('pose')} seated {b.get('seated')} "
                        f"bseat {b.get('bseat')} tb {b.get('tb')} lof {b.get('lof')} seen {('%s %.1fs' % (sv_[0], now - sv_[1])) if sv_ else '-'} pending {i in ctx.pending} "
                        f"gunwalk {i in gunuse.walk} mg {i in mg_gun} seatedmap {i in ctx.__dict__.get('seated', {})} quar {ctx.__dict__.get('quarantine', {}).get(i, 0) > now} owned {b.get('owned')} sol {b.get('sol')}")
    if pocket is not None and pocket.sites and now - pocket.__dict__.get("_wt", -1e9) >= 0.5:   # v59z219: does anybody climb the banks men got stuck under?
        pocket._wt = now; pocket.watch([(i, b["x"], b.get("y"), b["z"]) for i, b in on] + ([("H", human.pos[0], human.pos[1], human.pos[2])] if getattr(human, "pos", None) else []), now)
    if now - space_t[0] < 10.0: return
    space_t[0] = now; n_ = c5 = c10 = 0
    for i, b in on:
        pl = ctx.plan.get(i) or {}; cp = NAV.cps.get(pl.get("cp")) if NAV is not None and pl.get("state") == "OBJ" else None
        if cp is None or math.hypot(cp[0] - b["x"], cp[1] - b["z"]) < cp[2] + SPACE_NEAR_CP_M: continue
        t_ = hits.team.get(i); dmin = min((math.hypot(bj["x"] - b["x"], bj["z"] - b["z"]) for j, bj in on if j != i and hits.team.get(j) == t_), default=1e9)
        n_ += 1; c5 += dmin < 5.0; c10 += dmin < 10.0
        if dmin < 5.0 and ctx.stats.get("spacepair_log", 0) < 80:   # v58t (s7t42: spacing unchanged by v58s) - which legs / slots the close pairs are on
            j_ = min((j for j, bj in on if j != i and hits.team.get(j) == t_), key=lambda j: math.hypot(ctx.bots[j]["x"] - b["x"], ctx.bots[j]["z"] - b["z"])); pj_ = ctx.plan.get(j_) or {}
            ctx.inc("spacepair_log"); ctx.log(f"SPACEPAIR bot{i} {pl.get('cp')} lane {pl.get('lane')} slot {pl.get('lat')} leg {pl.get('br')} | bot{j_} {pj_.get('state')} {pj_.get('cp')} lane {pj_.get('lane')} slot {pj_.get('lat')} leg {pj_.get('br')} | {dmin:.1f} m at ({b['x']:.0f},{b['z']:.0f})")
    ctx.inc("space_samples", n_); ctx.inc("space_close5", c5); ctx.inc("space_close10", c10)
    for i, b in on:   # v59z75: the same sample for bots in a fight (USER s8t144: 5-6 bots within 5 m in combat) - fight_samples / fight_close5 / fight_clump3 (2+ mates within 5 m)
        pl = ctx.plan.get(i) or {}
        if pl.get("state") not in ("FIGHT", "NOCOVER", "UNDERFIRE", "FMOVE", "MOVE"): continue
        t_ = hits.team.get(i); nn_ = sum(1 for j, bj in on if j != i and hits.team.get(j) == t_ and math.hypot(bj["x"] - b["x"], bj["z"] - b["z"]) < 5.0)
        ctx.inc("fight_samples"); ctx.inc("fight_close5", 1 if nn_ >= 1 else 0); ctx.inc("fight_clump3", 1 if nn_ >= 2 else 0)
        if nn_ >= 3 and ctx.rn("fightclump_log") < 30:
            ctx.inc("fightclump_log"); ctx.log(f"FIGHTCLUMP bot{i} t{t_} {pl.get('state')} ({str(pl.get('why'))[:40]}) at ({b['x']:.0f},{b['z']:.0f}) pose {b.get('pose')}: {nn_} team mates within 5 m: " + ", ".join(f"bot{j} {(ctx.plan.get(j) or {}).get('state')}" for j, bj in on if j != i and hits.team.get(j) == t_ and math.hypot(bj["x"] - b["x"], bj["z"] - b["z"]) < 5.0))

def col_wait(i, b, pl, now):
    """-> True: wait this tick (a travelling teammate to the same point is within SPACE_M and nearer the point); at most SPACE_WAIT_MAX_S, then
    SPACE_COOL_S without waiting; never under fire / with an enemy in sight / near the point (the hold slots spread bots there)"""
    cp = NAV.cps.get(pl.get("cp")) if NAV is not None else None
    if cp is None: return False
    d_me = math.hypot(cp[0] - b["x"], cp[1] - b["z"])
    if d_me < cp[2] + SPACE_NEAR_CP_M or b.get("lof") == 1: return False   # v58b: lof -1 = unknown (cover.py: only 1 = in the line of fire); v58 tested truth -> never waited
    sv_ = perc.seen.get(i)
    if sv_ is not None and now - sv_[1] < 2.0:   # v58d: only a NEAR enemy in sight stops the spacing (s7t25: sightings at 200+ m kept it off)
        o_ = perc._obj(sv_[0])
        if o_ is None or math.hypot(o_["x"] - b["x"], o_["z"] - b["z"]) < SPACE_ENEMY_M: return False
    w_ = col_w.get(i)
    if w_ and w_[0] is None and now < w_[1]: return False
    t_ = hits.team.get(i); bx_, bz_ = b["x"], b["z"]
    for j, bj in ctx.bots.items():
        x_ = bj.get("x")   # s8t442 SAMEWORK: the distance first
        if j == i or x_ is None or abs(x_ - bx_) > SPACE_M or abs(bj["z"] - bz_) > SPACE_M or bj.get("kind") != 2 or bj.get("veh") not in (None, "0x00000000", "0") or hits.team.get(j) != t_ or math.hypot(x_ - bx_, bj["z"] - bz_) > SPACE_M: continue
        pj = ctx.plan.get(j)
        if not pj or pj.get("state") != "OBJ" or pj.get("cp") != pl.get("cp"): continue
        if pj.get("lat", 0) != pl.get("lat", 0): continue   # v58s: another lateral slot = another file, no queueing behind it
        if math.hypot(cp[0] - bj["x"], cp[1] - bj["z"]) < d_me - 1.0:
            if not w_ or w_[0] is None: w_ = col_w[i] = [now, 0.0]; ctx.inc("obj_space_wait_start")
            if now - w_[0] > SPACE_WAIT_MAX_S: col_w[i] = [None, now + SPACE_COOL_S]; return False
            ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); ctx.inc("obj_space_wait"); return True
    if w_ and w_[0] is not None: col_w[i] = [None, now + SPACE_COOL_S]
    return False

# ---- v58b (USER 2026-11-02 s7t24: swimmers stopped mid-river and drowned; others stuck against the bridge pier). FACTS s7t24: haz_swim_max_s 194,
# swimmers motionless to 0.1 m (bot20 (589.0,841.6) from 55 s to death; bot35 (701.8,827.5)); bot35 entered the water travelling (OBJ), saw enemies
# 218 m away with a Colt (out of range) -> plan None (fight / idle path) -> nobody drove it ('own' mode); the swim-exit MOVE was re-made 15798 times
# (the fight path dropped it every tick). In BF1942 a swimming soldier cannot use weapons [U - not checked in game data]. DESIGN [D]: a bot in a
# deep-water cell gets no fight logic: a swim-exit plan is driven; an OBJ / OBJHOLD plan keeps travelling; anything else -> the objective (or,
# with none, the nearest land). Progress check: < SWIM_STALL_M in SWIM_STALL_S -> that exit is excluded (pier, wall, steep bank) and the next
# nearest land is taken; a travelling swimmer that stalls starts the exit at once. Exit target = the land cell + SWIM_INLAND_M inland.
SWIM_STALL_S, SWIM_STALL_M, SWIM_INLAND_M = 4.0, 1.0, 2.0
swim_prog = {}
# s8t348 SLIDING ALONG A HULL IS A STALL (USER Iwo Jima co-op test 2026-12-06: men 'jumping into the water and subsequently drowning trying to enter a
# landing craft'). FACTS [V bf42brain.log]: bot41 / bot50 / bot54 / bot21 fell off the Enterprise's starboard side (naval.CRAFT_LEVEL), 'SWIM ... no
# objective -> land (590.5,1349.5) 494 m' straight through the carrier's hull: 'MOVE 450.0 m to go' 01:32:42 -> '420.7' 01:33:50 = 0.44 m/s (a free
# swimmer: bot4 2.2 m/s, 01:35:51-01:36:07), never a stall (>= 1 m every 4 s), dead at (389-392, 981) after ~120 s in the water. Nobody asked for a boat:
# the swim exit 'no objective' had no ride point (v59z219 asks for rides only on a ride_cp plan). RULE [D] (switch swimslow): a swim exit whose distance
# to its target shrank by less than SWIM_SLOW_MPS x SWIM_SLOW_S over SWIM_SLOW_S, farther than SWIM_SLOW_NEAR_M from it, is stalled (that land is
# excluded for this swimmer, never booked as a bad exit; the escape bearings may follow at once); a 'no objective' swim exit carries a ride point (the
# man's last objective, else the nearest point his team does not hold), so own landing craft at rest are asked for on the way (crew.swim_board).
SWIM_SLOW = _flag("swimslow", True)
SWIM_SLOW_S, SWIM_SLOW_MPS, SWIM_SLOW_NEAR_M = 10.0, 0.9, 6.0   # [D]
# v59z95 (FACT [V s8t163]: 119 logged stalls, 109 of them 'exit stalled (1)' - the list of failed exits lived in the plan, and the plan was
# replaced between stalls (the mover ended it at its target, hazards.py made the next one: haz_swim_exit 308) - so a swimmer went back to an
# exit it had just failed at (bot17 between x 1198 and 1205, 27 times)): the failed exits + the place of the first stall are kept per bot,
# outside the plan (hazards.py reads them too), and dropped after SWIM_MEM_S out of the water [D]
SWIM_MEM_S = 10.0
SWIM_ASHORE_S = 6.0   # [D] v59z95: longest walk on dry ground to the exit target before the exit plan is dropped
swim_mem = ctx.swim_mem = {}   # bot -> {"bad": [(x, z)..], "o": (x, z) of the first stall, "t": last tick in the water}
swim_seen = {}   # v59z186: bot -> (t, x, z) of its last swimming tick (real exits for Nav.note_exit)
# v59z225 CONFIRMED REAL EXITS (s325 analysis: swimmers loop over 5-6 exits at the German quay of Mimoyecques x 1096-1134 z 934-952, sim and real r1).
# FACTS [V p325 swimexit ana_confirm.py, 27 Mimoyecques replays]: of 1754 'real exits' by the v59z186 rule (the first dry tick <= 1.5 s / 6 m after a
# swimming one) 290 kept the man out of the water 8 s and ended 3 m or more away; at the quay (x 1030-1170 z 890-1010) 22 of 83: the slipway of Berlin_waterwall_M1
# (1098,938-942) 13 of 16, the ramp at (1044,984-986) 9 of 14, the east bank (1124-1134,946-952) 0 of 38 - men bob across the swim line (y 15.58 <->
# 15.65, back in 0.1 s) or climb its rocks to y 17.4 and slide back (0.4-6.9 s; replay 20261125-092152 soldier 4759 climbed 3.3 m before sliding back).
# Those false exits are the 'good' counts (1126,948)x4 (1128,948)x4 (1130,950)x6 (1134,952)x3 of swim_exits.json that keep the spots from ever turning
# bad (nav._sx_mark: bad > 2x good over 3x3 spots); SWIMEXITS r2 '426 real exits' in one round. NOW [D]: the first dry tick is a candidate; _swim_pend_sweep
# books it SWIM_REAL_S later when the same soldier is on foot, out of the water and SWIM_REAL_M or more from that point; a swimming tick before that
# drops it (swim_exit_false)
SWIM_REAL_S, SWIM_REAL_M = 8.0, 3.0
swim_pend = {}   # bot -> (t, x, z, soldier) of a candidate real exit
def _swim_pend_sweep(now):
    """v59z225: candidate real exits SWIM_REAL_S old -> Nav.note_exit, or dropped (CONFIRMED REAL EXITS)"""
    for i, pe_ in [q_ for q_ in swim_pend.items() if now - q_[1][0] >= SWIM_REAL_S]:
        swim_pend.pop(i, None); b = ctx.bots.get(i)
        if b is not None and b.get("kind") == 2 and b.get("sol") == pe_[3] and b.get("x") is not None and b.get("seated") != 1 and b.get("veh") in (None, "0x00000000", "0") and not NAV.swimming(b["x"], b["z"], b.get("y")) and math.hypot(b["x"] - pe_[1], b["z"] - pe_[2]) >= SWIM_REAL_M:
            k_ = NAV._k(b["x"], b["z"])
            if getattr(navmod, "SWIMTRAP_ON", False) and (k_ is None or NAV.grid[k_] or k_ in NAV.deck or k_ in NAV.deck_tail or NAV.deck_end_land(k_)):   # s8t473 SWIMTRAP (rule at navmod.SWIMTRAP_ON): in the dry shallows at a blocked bank / under a deck is no way out [V bot59 booked (1200,458) x2, (1192,460)]
                ctx.inc("swim_exit_trap"); continue
            try:
                if NAV.note_exit(pe_[1], pe_[2], True) is False: ctx.inc("swim_exit_real_refused")   # s8t336 (nav.SX_FIN): a dead end (no route from there) is no real exit
                else: ctx.inc("swim_exit_real"); _swim_team_ok(i, pe_[1], pe_[2])
            except Exception: ctx.inc("swim_note_exc")
        else: ctx.inc("swim_exit_unconfirmed")

def _swim_target(b, land):
    dx, dz = land[0] - b["x"], land[1] - b["z"]; L = math.hypot(dx, dz) or 1.0
    px, pz = land[0] + dx / L * SWIM_INLAND_M, land[1] + dz / L * SWIM_INLAND_M
    k_ = NAV._k(px, pz)
    return (px, pz) if (k_ is not None and not NAV.grid[k_] and not NAV.water[k_] and not NAV.is_wet(px, pz)) else land

# v59z225 CLIMB POINTS. FACTS [V replays 20261130-234111 soldiers 1346 / 2067 (= r1 bot45 23:47:53 / bot32 23:50:08), 20261130-235034 soldier 1608,
# simsolid XPack2_Mimoyecques.npz, nav_bld.bin]: this stretch of the German quay has one way out, the slipway of Berlin_waterwall_M1 (x 1084-1102,
# z 938.5-941.5), rising west 0.55 m/m (floor 13.0 at x 1102 -> 19.7 at x 1086, then the walkway at y 20-21 to the gap at x 1116); a swimmer is lifted
# where its floor is about 1.35 m under the water (body point = floor + 1.0, swimming = body < water - 0.35): x 1097.0-1097.7 in all 16 replay exits
# there, then he walks west (heading 255-272). The learned exits (1098,942) / (1098,938) are 2 m keys of the waterline point; the walking map calls the
# slipway deep water (its terrain is the sea bed), so _swim_target kept the key itself and 'within 1 m of the target while swimming' booked a stall
# 0.6-1.4 m short of the lift line: sim (1098.8,942.2) / (1098.2,938.9), real r1 bot32 (1099.0,942.2) / (1098.2,938.9); r1 bot45 / bot32 got out only
# because their NEXT target pulled them across x 1097.5, and the deck walk took them on from there ('DECK bot53 MOVE on a deck at (1097.7,15.7,938.6)'
# -> 'NAV3D PRE plan (1097.25,14.77,938.75) (1088.00,19.66,938.25) .. (1118.25,19.92,935.25)' in s325_mimo2). NOW [D]: an exit point in a wet /
# deep-water cell is looked up in the building map (nav3d.pg): the node within SWIM_CLIMB_R whose floor is within SWIM_LIFT_BAND of SWIM_LIFT_DY under the
# water (away from edges first, then nearest) starts the shortest walk (nodes no deeper than SWIM_FOOT_M, at most SWIM_CLIMB_MAXD) to the first node
# SWIM_OUT_DY or less under the water = the climb point. The swimmer goes to SWIM_APPROACH_M seaward of the start on that line first (the slipway's side
# faces stand above the water west of x 1095.5), then to the climb point (plan keys sx_via / sx_climb). No such walk (terrain banks, quay walls) -> the
# old target. [V p325 proto_map.py: of the 40 / 30 most used learned exits it aims Mimoyecques (1098,942) -> (1095.0,941.0) via (1100,941) and (838,940)
# -> (836.5,940.0) (4 of 7 replay exits there real), Anzio only (1204,1128); the west ramp (1044,984) -> (1041.0,984.0) = where men stood up in the
# replays (1041.2-1041.5,983.2-983.8)]
SWIM_LIFT_DY, SWIM_LIFT_BAND, SWIM_FOOT_M, SWIM_OUT_DY = 1.35, 0.5, 2.0, 0.2
SWIM_CLIMB_R, SWIM_CLIMB_MAXD, SWIM_APPROACH_M, SWIM_VIA_M = 3.0, 8.0, 2.0, 1.5
SWIM_CLIMB_POPS = 1500   # (review s8t325) at most this many building-map nodes per climb search: a big flooded floor within 8 m at 0.25 m spacing could expand ~3000 (a one-off 50-100 ms hitch); a capped search = no climb point (cached)
swim_climb = {}   # 2 m spot of an exit point -> ((approach x, z), (climb x, z), walk m) or None; the building map does not change in a round
def _swim_climb(x, z):
    """-> ((approach x, z), (climb x, z), walk m) of the building-map way out of the water at exit point (x, z), or None (v59z225 CLIMB POINTS)"""
    G = nav3d.pg if NAV3D else None; wl_ = getattr(NAV, "wl", None)
    if G is None or wl_ is None: return None
    key_ = (int(round(x / 2.0)) * 2, int(round(z / 2.0)) * 2)
    if key_ in swim_climb: return swim_climb[key_]
    import heapq
    r_ = int(math.ceil(SWIM_CLIMB_R / G.g)); i0_, j0_ = round(x / G.g), round(z / G.g); cand = []; res = None
    for di_ in range(-r_, r_ + 1):
        for dj_ in range(-r_, r_ + 1):
            for k_ in G.cell.get((i0_ + di_, j0_ + dj_), ()):
                p_ = G.p(k_); d_ = math.hypot(p_[0] - x, p_[2] - z)
                if d_ <= SWIM_CLIMB_R and abs(p_[1] - (wl_ - SWIM_LIFT_DY)) <= SWIM_LIFT_BAND: cand.append((1 if G.flags[k_] & 24 else 0, d_, k_))   # flags 8 / 16: an edge within 2 cells
    if cand:
        s_ = min(cand)[2]; S_ = G.p(s_); dist_ = {s_: 0.0}; pq_ = [(0.0, s_)]; pops_ = 0
        while pq_:
            c_, k_ = heapq.heappop(pq_); pops_ += 1
            if pops_ > SWIM_CLIMB_POPS: res = None; ctx.inc("swim_climb_cap"); break
            if c_ > dist_[k_]: continue
            P_ = G.p(k_)
            if P_[1] >= wl_ - SWIM_OUT_DY and not (PIEROUT_ON and NAV is not None and (NAV.under_deck(P_[0], P_[2], P_[1] + 1.0) or _ud_roof(P_[0], P_[2], P_[1] + 1.0))):   # s8t457 PIEROUT: never out under a deck
                L_ = math.hypot(P_[0] - S_[0], P_[2] - S_[2])
                if L_ > 0.1: res = ((S_[0] - (P_[0] - S_[0]) / L_ * SWIM_APPROACH_M, S_[2] - (P_[2] - S_[2]) / L_ * SWIM_APPROACH_M), (P_[0], P_[2]), round(c_, 1))
                break
            for m_ in G.nbrs(k_):
                Q_ = G.p(m_)
                if Q_[1] < wl_ - SWIM_FOOT_M: continue
                n_ = c_ + math.dist(P_, Q_)
                if n_ <= SWIM_CLIMB_MAXD and n_ < dist_.get(m_, 1e9): dist_[m_] = n_; heapq.heappush(pq_, (n_, m_))
    swim_climb[key_] = res; ctx.inc("swim_climb_found" if res else "swim_climb_none")
    return res
def _swim_aim(i, b, pl):
    """v59z225: a swim-exit plan whose land point lies in a wet / deep-water cell heads for its climb point (CLIMB POINTS) -> True when it does"""
    pl["sx_aimed"] = True; ld_ = pl.get("land") or pl.get("target")
    if not ld_ or "escape" in str(pl.get("why")) or not (NAV.is_wet(ld_[0], ld_[1]) or NAV.in_water(ld_[0], ld_[1])): return False
    t_ = pl.get("target")   # (review s8t325) only while the plan's own target is wet: a target _swim_target already pushed into an open dry cell works as it is
    if t_ and not (NAV.is_wet(t_[0], t_[1]) or NAV.in_water(t_[0], t_[1])): return False
    try: c_ = _swim_climb(ld_[0], ld_[1])
    except Exception as e_:
        c_ = None; ctx.inc("swim_climb_exc")
        if ctx.rn("swim_climb_exc") <= 3: ctx.log(f"SWIM climb exception {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
    if c_ is None: return False
    k_ = NAV._k(c_[0][0], c_[0][1]); via_ = k_ is not None and not NAV.grid[k_] and math.hypot(c_[0][0] - b["x"], c_[0][1] - b["z"]) >= SWIM_VIA_M
    via_ = via_ and math.hypot(c_[1][0] - b["x"], c_[1][1] - b["z"]) > math.hypot(c_[1][0] - c_[0][0], c_[1][1] - c_[0][1])   # (review s8t325) a man already between the approach point and the lift line is not sent back seaward
    pl["sx_climb"] = c_[1]; pl["sx_via"] = via_; pl["target"] = c_[0] if via_ else c_[1]; ctx.inc("swim_climb_aim")
    if ctx.stats.get("swim_climb_log", 0) < 40:
        ctx.inc("swim_climb_log"); ctx.log(f"SWIM bot{i} at ({b['x']:.1f},{b['z']:.1f}) exit ({ld_[0]:.1f},{ld_[1]:.1f}) climbs out at ({c_[1][0]:.1f},{c_[1][1]:.1f}) ({c_[2]:.1f} m on the building map)" + (f" via ({c_[0][0]:.1f},{c_[0][1]:.1f})" if via_ else ""))
    return True

# v59z227 / s8t327 WET EXIT PUSH-ON (USER 2026-12-02 after the 02:00 Mimoyecques round: 'Yes, look into Island swim stalls'). FACTS [V brain logs 12-02 02:00 +
# 12-01 23:06, replays 20261202-020018 / 20261201-230640 + 27 older Mimoyecques replays, Heightmap.raw, the walking map; scratchpad p327\island\ana isl_tracks.py,
# lifts.py, keys_vs_dry.py, navcells.py, geomap.py, slope.py]: the 'exit stalled' lines at the Allied island's west shore are no stalls. 10 of 14 (02:00) stopped
# at (915.1,1508.4), 0.98 m from the learned exit (916,1508); 10 of 21 (23:06) at (909.0-909.8,1510.1-1511.0), 0.8 m from (910,1510). Both keys are 2 m points in
# deep-water cells (terrain 14.27 / 13.63, water 16.0) on a 40-47 deg terrain beach where men DO get out: in 29 replays (910,1510) 67 of 101 exits held 8 s
# (lifted at x 910.1-910.8 z 1510.4-1510.9, climbing NE), (916,1508) 20 of 24 (lifted at (915.4-915.6,1508.5-1508.6), climbing NNE) - 'within 1 m of the target
# while still swimming' (swim_step) booked the stall 0.3-1 m short of the lift line: _swim_target keeps a wet key (the cells behind it are blocked slope cells)
# and _swim_climb finds no building-map node on a terrain beach (swim_climb_none 25 in the 02:00 round). Each such stall wrote a 'bad' count on a real exit
# (swim_exits.json (916,1508) 21 good / 19 bad, (910,1510) 101 / 88) and a team spot; the next land was the open quay top behind the wall ((913.5,1513.5):
# 12-01 bot56 = replay pid 198 then walked the waterline 45 s, crouched against a 41-42 deg bank) or (916,1508); the confirmed exit a second later wiped the
# team spot (4.5 m < SWIM_TEAM_CLEAR_M), so the next man stalled there again - the 'repeats'. Same at the German beach west of the bridge: 02:00 bot6
# (02:02:12-02:02:32), bot22 (02:12:53-02:13:17), bot25 stalled 0.95-0.98 m short of (910,972) (904,970) (898,968) (888,968) - real exits ((904,970) 10 of 11
# held, climbing SSW). NOW [D]: a swimmer within 1 m of a wet / deep-water target (no climb point, no escape bearing) is not stalled the first time: the plan
# heads on to the nearest open dry walking cell behind that target (Nav._nearest_land ring search SWIM_ON_R cells, his failed exits skipped) when it lies
# within SWIM_ON_M of it (plan key sx_on, once per plan); no such cell -> the old stall. The 4 s no-progress stall is unchanged, so a push-on against a wall
# costs at most SWIM_STALL_S once. SWIM_ON_M [V keys_vs_dry.py over the 100 learned keys of Mimoyecques with n >= 2]: of the wet keys, real ones (>= 2 held
# exits, >= half of all) with dry land within 3 / 4 / 4.5 / 5 m: 9 / 17 / 18 / 20 of 28, false ones (>= 3 exits, none held - sea walls (952,984) 0 of 17,
# (936,980) 0 of 12) 1 / 1 / 2 / 5 of 28; island (910,1510) -> dry land 3.5 m, (916,1508) 2.9 m, German beach (904,970) 3.5 m, (898,968) 2.5 m; the false
# sea-wall keys 8.5-9.8 m (no push-on). Switch swimon (0 = the v59z225 stall at 1 m).
SWIM_ON = _flag("swimon", True)   # switch swimon
SWIM_ON_R, SWIM_ON_M = 4, 4.5   # [V s8t327 review: 12-01 23:10:43/23:10:57 bank learns by bot56 closed (912,1512)/(913,1512) at runtime (learned_blocks.json 1 event each) -> A's dry cell 3.54 m -> 4.30 m; at 4.0 push-on off at A (0/5), at 4.5 on (5/5, stand-up 1.0-1.15 m); keys_vs_dry at 4.5: real 18/28, false 2/28 (+(802,912))]
def _swim_on(i, b, pl, now):
    """v59z227 WET EXIT PUSH-ON: swimmer i is within 1 m of his swim-exit target and still swimming; a wet / deep-water target (no climb point, no escape)
    -> the plan heads on to the open dry walking cell behind it (once per plan) -> True; else False (the caller books the stall as before)"""
    if pl.get("sx_on") or pl.get("sx_climb") or "escape" in str(pl.get("why")): return False
    t_ = pl.get("target")
    if not t_ or not (NAV.is_wet(t_[0], t_[1]) or NAV.in_water(t_[0], t_[1])): return False
    pl["sx_on"] = True
    try: lb_ = NAV._nearest_land(t_[0], t_[1], SWIM_ON_R, [q_ for q_ in (pl.get("bad") or ()) if q_], 0)
    except Exception as e_:
        lb_ = None; ctx.inc("swim_on_exc")
        if ctx.rn("swim_on_exc") <= 3: ctx.log(f"SWIM push-on exception {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
    if lb_ is None or math.hypot(lb_[0] - t_[0], lb_[1] - t_[1]) > SWIM_ON_M: ctx.inc("swim_on_none"); return False
    pl["target"] = (lb_[0], lb_[1]); pl["prog"] = [now, b["x"], b["z"]]; ctx.inc("swim_on")
    if ctx.stats.get("swim_on_log", 0) < 40:
        ctx.inc("swim_on_log"); ctx.log(f"SWIM bot{i} at ({b['x']:.1f},{b['z']:.1f}) still in the water at its exit ({t_[0]:.1f},{t_[1]:.1f}) - on to the dry land behind it ({lb_[0]:.1f},{lb_[1]:.1f}) {math.hypot(lb_[0] - b['x'], lb_[1] - b['z']):.1f} m")
    return True

# v59z192 (s8t283 sim GuadalCanal: swim_exit_noland 8387 in 4 min, each a full 80-ring nearest_land search of ~7 ms, see nav.FAR_LAND_M): the
# land search reaches FAR_LAND_M (coarse sample past rmax), and a search that found nothing is not repeated for SWIM_NOLAND_S unless the
# swimmer moved SWIM_NOLAND_M [D]
SWIM_NOLAND_S, SWIM_NOLAND_M = 5.0, 15.0
swim_noland = {}   # bot -> (t, x, z) of its last land search that found nothing
# v59z225 TEAM STALL MEMORY. FACTS [V s325_mimo2 brain.log 20:29:24-20:37:29 + real r1 23:49:47-23:50:08]: bot53, bot27, bot45 (twice) and bot9 in the sim
# and bot32 in the real round each stalled through the same exits (1126,948) (1130,950) (1134,952) (1098,942) (1098,938) - every swimmer found them anew,
# the failed list lived per man (swim_mem, dropped SWIM_MEM_S after he left the water); swimmers reached that quay 20:29:24, 20:29:38, 20:30:47, 20:36:58,
# 20:36:59 (sim) and 23:47:06-23:49:49 (r1) - gaps of up to 7.5 min. NOW [D]: a stall within SWIM_TEAM_NEAR_M of its exit is kept per team and 2 m spot
# with a weight that halves every SWIM_TEAM_HALF_S; while it is SWIM_TEAM_MIN or more every swimmer of that team excludes the spot (nearest_land
# 'exclude': dry cells within 3 m, learned exits within nav.SX_EXCL_M); a confirmed real exit within SWIM_TEAM_CLEAR_M wipes it; a land search that finds
# nothing with the team's spots is repeated without them. A climb point (CLIMB POINTS) is never kept: a swimmer stalls there only when the approach was
# blocked (a mate on the slipway foot, a side face), and that must not shut the only way out of a quay for ten minutes - his own list still has it
SWIM_TEAM_HALF_S, SWIM_TEAM_MIN, SWIM_TEAM_NEAR_M, SWIM_TEAM_CLEAR_M = 600.0, 0.5, 4.0, 5.0
# (review s8t325) the team-excluded land is taken only while it is at most SWIM_TEAM_EXTRA_M farther than the plain nearest land (same idea as
# nav.SX_GOOD_EXTRA_M): one stall at a good cluster (real Anzio harbour (1076-1080,1590): 64 plans, 4 stalls) must not send the team far round -
# swimmers take damage from 90 s in the water; the plain search runs only when the excluded land is over SWIM_TEAM_FAR_M away. Spots are given out
# within SWIM_TEAM_R_M of the swimmer (nav rmax 80 + SX_GOOD_EXTRA_M 40: real logs have up to 74 stalls a round, the exclude list is scanned per
# cell) and dropped below SWIM_TEAM_DROP
SWIM_TEAM_EXTRA_M, SWIM_TEAM_FAR_M, SWIM_TEAM_R_M, SWIM_TEAM_DROP = 40.0, 10.0, 120.0, 0.05
swim_team = {}   # (team, x2, z2) of a 2 m spot -> [weight, t of the last stall]
def _swim_team_note(i, x, z, now):
    k_ = (hits.team.get(i), int(round(x / 2.0)) * 2, int(round(z / 2.0)) * 2); w_ = swim_team.get(k_)
    swim_team[k_] = [(w_[0] * 0.5 ** ((now - w_[1]) / SWIM_TEAM_HALF_S) if w_ else 0.0) + 1.0, now]; ctx.inc("swim_team_note")
    for q_ in [q_ for q_, v_ in swim_team.items() if v_[0] * 0.5 ** ((now - v_[1]) / SWIM_TEAM_HALF_S) < SWIM_TEAM_DROP]: swim_team.pop(q_, None)
def _swim_team_ex(i, now, x=None, z=None):
    """-> [(x, z)] spots this bot's team saw a swim exit stall at lately (v59z225 TEAM STALL MEMORY), within SWIM_TEAM_R_M of (x, z) when given"""
    t_ = hits.team.get(i)
    return [(k_[1] + 0.0, k_[2] + 0.0) for k_, w_ in swim_team.items() if k_[0] == t_ and w_[0] * 0.5 ** ((now - w_[1]) / SWIM_TEAM_HALF_S) >= SWIM_TEAM_MIN
            and (x is None or math.hypot(k_[1] - x, k_[2] - z) <= SWIM_TEAM_R_M)]
def _swim_team_land0(i, x, z, now, bad, find):
    """v59z225 (review s8t325): land for swimmer i at (x, z) avoiding his team's recent stall spots unless that land is more than SWIM_TEAM_EXTRA_M
    farther than the plain nearest land; find(exclude) -> land or None (bf42brain _swim_land and hazards.py's 55 s exit; s8t361: through _swim_team_land)"""
    tx_ = _swim_team_ex(i, now, x, z); lt_ = find(list(bad) + tx_) if tx_ else None
    if lt_ is None: return find(list(bad))
    dt_ = math.hypot(lt_[0] - x, lt_[1] - z)
    if dt_ > SWIM_TEAM_FAR_M:
        lp_ = find(list(bad))
        if lp_ is not None and dt_ > math.hypot(lp_[0] - x, lp_[1] - z) + SWIM_TEAM_EXTRA_M: ctx.inc("swim_team_far"); return lp_
    ctx.inc("swim_team_used"); return lt_
# s8t361 SWIMEXITMEM (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log round 2 21:41:48-21:43:18 SWIM bot52, round 1 SWIM bots 25 / 16 / 23]:
# bot52's flank path (LANE right via (1288,1052)) led him into the lagoon five times; each time 'the way to ALLIES_north_base crosses 132-184 m of deep water
# - to land, waits for a ride -> land (1266.0,846.0) / (1270.0,848.0) ... 0 exits excluded', 1 s later 'exit stalled (1)' -> the other exit (1277.5,832.5) /
# (1282.5,836.5): his failed list (swim_mem) went SWIM_MEM_S after he got out and the team spot (TEAM STALL MEMORY) did not hold - he swam back to the exit
# that had failed (90 s there); bot58 59 + 35 s, bot54 34 + 40 s, bot41 38 + 20 s, bot51 40 s at the same bank; round 1 'exit stalled' at (1266.6,846.7) for
# bots 25, 16, 23. RULE [D] (switch swimexitmem): every stalled exit target (no escape bearing) is kept per man SWIM_XMEM_S, across plans and out of the water;
# a spot (within SWIM_XTEAM_R) where SWIM_XTEAM_N or more men of a team stalled within SWIM_XMEM_S is kept for that team until SWIM_XMEM_S after its last
# stall (a man who got near it - SWIM_TEAM_NEAR_M, no climb point, no 'slides along' stall; a confirmed real exit does not wipe it); every land search through
# _swim_team_land (the swim exits here, hazards.py's 55 s exit) leaves both out; a search that finds nothing with them runs without them
SWIM_XMEM = _flag("swimexitmem", True)
SWIM_XMEM_S, SWIM_XTEAM_N, SWIM_XTEAM_R, SWIM_XMEM_N = 60.0, 2, 4.0, 12
swim_xmem = {}    # bot -> [(x, z, t)] of his stalled exit targets
swim_xteam = []   # [team, x, z, {bot: t of his stall}, t armed (2+ men) or None]
def _swim_xmem_note(i, x, z, now, team_ok):
    """s8t361 SWIMEXITMEM: swimmer i stalled at exit (x, z); team_ok = he got near it (the team spot counts him)"""
    swim_xmem[i] = ([q_ for q_ in swim_xmem.get(i, ()) if now - q_[2] < SWIM_XMEM_S and math.hypot(q_[0] - x, q_[1] - z) > 1.0] + [(x, z, now)])[-SWIM_XMEM_N:]; ctx.inc("swim_xmem_note")
    swim_xteam[:] = [s_ for s_ in swim_xteam if (s_[4] is not None and now - s_[4] < SWIM_XMEM_S) or any(now - t_ < SWIM_XMEM_S for t_ in s_[3].values())]
    if not team_ok: return
    t_ = hits.team.get(i); s_ = next((s_ for s_ in swim_xteam if s_[0] == t_ and math.hypot(s_[1] - x, s_[2] - z) <= SWIM_XTEAM_R), None)
    if s_ is None: s_ = [t_, x, z, {}, None]; swim_xteam.append(s_)
    s_[3][i] = now
    for j_ in [j_ for j_, tj_ in s_[3].items() if now - tj_ >= SWIM_XMEM_S]: s_[3].pop(j_, None)
    if len(s_[3]) >= SWIM_XTEAM_N:
        if s_[4] is None: ctx.inc("swim_xmem_team")
        s_[4] = now
def _swim_xmem_ex(i, now, x=None, z=None, own=True, team=True):
    """s8t361 SWIMEXITMEM -> [(x, z)] exits swimmer i must not be sent to now: his own stalls and his team's 2+ men spots of the last SWIM_XMEM_S"""
    out = [(q_[0], q_[1]) for q_ in swim_xmem.get(i, ()) if now - q_[2] < SWIM_XMEM_S] if own else []; t_ = hits.team.get(i)
    if team: out += [(s_[1], s_[2]) for s_ in swim_xteam if s_[0] == t_ and s_[4] is not None and now - s_[4] < SWIM_XMEM_S and (x is None or math.hypot(s_[1] - x, s_[2] - z) <= SWIM_TEAM_R_M)]
    return out
def _swim_xmem_add(i, now, x, z, bad):
    """s8t361 SWIMEXITMEM REVIEW -> (his own stalls, his team's 2+ men spots) not already in bad: the exits a land search through _swim_team_land adds"""
    nb_ = lambda q_: not any(p_ and abs(q_[0] - p_[0]) < 0.01 and abs(q_[1] - p_[1]) < 0.01 for p_ in bad)
    return [q_ for q_ in _swim_xmem_ex(i, now, x, z, team=False) if nb_(q_)], [q_ for q_ in _swim_xmem_ex(i, now, x, z, own=False) if nb_(q_)]
def _swim_team_land(i, x, z, now, bad, find):
    """s8t361 SWIMEXITMEM (rules at SWIM_XMEM): _swim_team_land0 with the man's own and his team's fresh stalled exits left out too; nothing found with them
    -> the search without them. Switch off = _swim_team_land0 as before. s8t361 REVIEW: his own stalls are left out uncapped (as his per-man bad list);
    the team spots only while that land is at most SWIM_TEAM_EXTRA_M farther than the land found without them (the v59z225 cap; swim_xmem_far) - a crowding
    stall at a quay must not send the whole team to far land for 60 s (water damage from 90 s); nothing found with both -> his own stalls alone, then none"""
    xo_, xt_ = _swim_xmem_add(i, now, x, z, bad) if SWIM_XMEM else ([], [])
    if xo_ or xt_:
        r_ = _swim_team_land0(i, x, z, now, list(bad) + xo_ + xt_, find)
        if r_ is not None and xt_ and math.hypot(r_[0] - x, r_[1] - z) > SWIM_TEAM_FAR_M:
            r2_ = _swim_team_land0(i, x, z, now, list(bad) + xo_, find)
            if r2_ is not None and math.hypot(r_[0] - x, r_[1] - z) > math.hypot(r2_[0] - x, r2_[1] - z) + SWIM_TEAM_EXTRA_M: ctx.inc("swim_xmem_far"); r_ = r2_
        if r_ is None and xo_ and xt_: r_ = _swim_team_land0(i, x, z, now, list(bad) + xo_, find)
        if r_ is not None: ctx.inc("swim_xmem_excl"); return r_
        ctx.inc("swim_xmem_noland")
    return _swim_team_land0(i, x, z, now, bad, find)
# s8t361 LANEDRY (USER 2026-12-06 Wake test: fix them all). FACTS [V bf42brain.log round 2 21:40:43-21:43:18 LANE / SPACEPAIR / SWIM bot52]: 'LANE bot52
# ALLIES_north_base right via (1288,1052)'; his flank path ('leg vpath' at (1264,831) 21:41:42) ran into the lagoon: 'SWIM bot52 at (1264.3,848.0) the way
# to ALLIES_north_base crosses 184 m of deep water - to land, waits for a ride' 21:41:48; back ashore his kept lane (lane_mem) took him in again (21:42:02,
# 21:42:21, 21:42:45, 21:43:08: 132-176 m); on land WETHOLD never held him (crew.dry_route: a dry walk to the point exists) - only the flank path was wet.
# RULE [D] (switch lanedry): a man on dry ground whose flank walk (the via path, or the via field's next waypoint) enters deep water within LANEDRY_LOOK_M at
# a point whose straight line to his objective crosses crew WET_CROSS_M or more of deep water while his team has a ride (crew._wet_ride) - where crew.swim_wet
# would send him back ashore - gives the flank up there (LANEDROP 'wet'; lane_mem: the main route from here); a pocket swim (pocket.swims) and a man the
# WETHOLD STALL let go (crew._wsgo within WETSTALL_KEEP_S) keep it. Checked at most every LANEDRY_EVERY_S per man unless he moved LANEDRY_MOVE_M
LANEDRY_ON = _flag("lanedry", True)
LANEDRY_LOOK_M, LANEDRY_EVERY_S, LANEDRY_MOVE_M = 60.0, 1.0, 3.0
lanedry_c = {}   # (bot, kind) -> (t, x, z, cp, result) of his last check (s8t361 review: one per call site - 'path' = the via path, 'field' = the via field's next leg)
def _via_wet(i, b, pl, pts, now, kind="path"):
    """s8t361 LANEDRY (rules at LANEDRY_ON) -> True when bot i's flank walk points pts lead him into deep water crew.swim_wet would send him back from"""
    if not (CREW_ON and VEH_ON) or NAV is None or getattr(NAV, "water", None) is None or b.get("x") is None or not pts: return False
    c_ = lanedry_c.get((i, kind))
    if c_ is not None and now - c_[0] < LANEDRY_EVERY_S and c_[3] == pl.get("cp") and math.hypot(b["x"] - c_[1], b["z"] - c_[2]) < LANEDRY_MOVE_M: return c_[4]
    r_ = False
    try: r_ = _via_wet0(i, b, pl, pts, now)
    except Exception as e_:
        ctx.inc("lane_dry_exc")
        if ctx.rn("lane_dry_exc") <= 3: ctx.log(f"LANEDRY exception bot{i}: {e_!r}")
    lanedry_c[(i, kind)] = (now, b["x"], b["z"], pl.get("cp"), r_)
    return r_
def _via_wet0(i, b, pl, pts, now):
    if NAV.swimming(b["x"], b["z"], b.get("y")): return False   # a swimmer: the swim rules
    cps_ = crew.cp_list() or {}; cp_ = pl.get("cp")
    if cp_ not in cps_: return False
    pk_ = getattr(ctx, "pocket", None)
    if pk_ is not None and pk_.swims(i, b, now): return False
    if getattr(crew_mod, "WETSTALL_ON", False) and now - (crew.__dict__.get("_wsgo") or {}).get(i, -1e9) < getattr(crew_mod, "WETSTALL_KEEP_S", 0.0): return False
    e_ = None; px, pz = b["x"], b["z"]; L_ = 0.0
    for q_ in pts:
        dx, dz = q_[0] - px, q_[1] - pz; d_ = math.hypot(dx, dz); n_ = max(1, int(d_))
        for k_ in range(1, n_ + 1):
            if L_ + d_ * k_ / n_ > LANEDRY_LOOK_M: break
            if NAV.in_water(px + dx * k_ / n_, pz + dz * k_ / n_): e_ = (px + dx * k_ / n_, pz + dz * k_ / n_, L_ + d_ * k_ / n_); break
        L_ += d_; px, pz = q_[0], q_[1]
        if e_ is not None or L_ > LANEDRY_LOOK_M: break
    if e_ is None: return False
    tx, tz = cps_[cp_][0], cps_[cp_][1]; n_ = int(math.hypot(tx - e_[0], tz - e_[1]) // 4.0)
    w_ = sum(1 for k_ in range(1, n_) if NAV.in_water(e_[0] + (tx - e_[0]) * k_ / n_, e_[1] + (tz - e_[1]) * k_ / n_)) * 4.0 if n_ > 1 else 0.0   # = crew._wet_cross's line from a swimmer
    if w_ < crew_mod.WET_CROSS_M or not crew._wet_ride(crew.team(i)): return False
    ctx.inc("lane_dry_wet")
    if ctx.rn("lane_dry_wet") <= 40:
        ctx.log(f"LANEDRY bot{i} t{crew.team(i)} {cp_} {pl.get('lane')} flank at ({b['x']:.1f},{b['z']:.1f}): its path enters deep water at ({e_[0]:.1f},{e_[1]:.1f}) {e_[2]:.0f} m on,"
                f" the swim from there to {cp_} crosses {w_:.0f} m of deep water and the team has a ride - flank given up, the main route")
    return True
def _swim_team_ok(i, x, z):
    t_ = hits.team.get(i)
    for k_ in [k_ for k_ in swim_team if k_[0] == t_ and math.hypot(k_[1] - x, k_[2] - z) <= SWIM_TEAM_CLEAR_M]: swim_team.pop(k_, None); ctx.inc("swim_team_clear")
ctx.swim_team_ex = _swim_team_ex; ctx.swim_team_land = _swim_team_land   # hazards.py (the 55 s deep-water exit)
swim_cp = {}   # s8t440 SWIMSHORE: bot -> (point he was travelling to, t) while swimming
SWIM_CP_S = 90.0   # [D]
def _swim_cp(i, now):
    c_ = swim_cp.get(i); return c_[0] if c_ is not None and now - c_[1] < SWIM_CP_S else None
def _swim_land(i, b, now, bad=()):
    """-> the swim-exit land point for swimmer i (nav.nearest_land, learned exits, far fallback) or None (v59z192)"""
    nl_ = swim_noland.get(i)
    if nl_ is not None and now - nl_[0] < SWIM_NOLAND_S and math.hypot(b["x"] - nl_[1], b["z"] - nl_[2]) < SWIM_NOLAND_M:
        ctx.inc("swim_noland_cached"); return None
    # v59z225: not where the team stalled lately (TEAM STALL MEMORY, _swim_team_land); v59z186: learned real exits / stall spots (Nav SWIM EXITS LEARNED)
    land = _swim_team_land(i, b["x"], b["z"], now, bad, lambda ex_: NAV.nearest_land(b["x"], b["z"], exclude=ex_, learned=True, far=True, toward=_swim_cp(i, now)))
    if land is None: swim_noland[i] = (now, b["x"], b["z"])
    else: swim_noland.pop(i, None)
    return land

def _swim_lane(i, b, pl):
    """s8t440 SWIMSHORE (rule at nav.SWIMSHORE_ON): a swim-exit plan whose way bends round a wall heads for the bend (pl['sx_lane']); at the bend the next one, then the land"""
    pl["sx_laned"] = True; ld_ = pl.get("land")
    if not ld_ or pl.get("sx_climb") or "escape" in str(pl.get("why")) or not hasattr(NAV, "swim_via"): return
    v_ = NAV.swim_via(b["x"], b["z"], ld_[0], ld_[1])
    if v_ is None:
        if pl.pop("sx_lane", None): pl["target"] = _swim_target(b, ld_)
        return
    if not pl.get("sx_lane"):
        ctx.inc("swim_lane")
        if ctx.rn("swim_lane") <= 40: ctx.log(f"SWIM bot{i} at ({b['x']:.1f},{b['z']:.1f}) the bank there cannot be climbed -> out at ({ld_[0]:.1f},{ld_[1]:.1f}) by ({v_[0]:.1f},{v_[1]:.1f})")
    pl["sx_lane"] = True; pl["target"] = v_
SWIM_LANE_M = 2.0   # [D] s8t440: this near a bend the next leg starts
# s8t490 SWIMAGAIN. FACTS [V soak 12-21 05:09-05:16, FH_Alpenfestung (1324,941)]: a man was sent to the same exit (1319.5,940.5) five times in 4 minutes, '0 exits excluded' each time: the bank there is too steep, but as soon as he stands on its
# foot he is no swimmer, his plan goes back to OBJ, he slides back in - so no exit ever 'stalled' and nothing was learned. RULE [D]: back in the water within SWIM_AGAIN_M of where the same exit was given him before, SWIM_AGAIN_N times
# within SWIM_AGAIN_S = that exit failed: excluded for him and noted for the map (as a stalled one). Switch swimagain
SWIMAGAIN_ON = _flag("swimagain", True); SWIM_AGAIN_N, SWIM_AGAIN_S, SWIM_AGAIN_M = 2, 150.0, 10.0; swim_again = {}
def _swim_failed(i, b, land, now):
    """True when exit 'land' brought man i back into the water here before (SWIMAGAIN)"""
    c_ = swim_again.get(i)
    if c_ is None or c_["sol"] != b.get("sol") or now - c_["t"] > SWIM_AGAIN_S or math.hypot(land[0] - c_["land"][0], land[1] - c_["land"][1]) > 2.0 or math.hypot(b["x"] - c_["x"], b["z"] - c_["z"]) > SWIM_AGAIN_M:
        swim_again[i] = dict(sol=b.get("sol"), t=now, land=(land[0], land[1]), x=b["x"], z=b["z"], n=1); return False
    if now - c_["t"] < 5.0: return False   # the same try
    c_["n"] += 1; c_["t"] = now
    return c_["n"] > SWIM_AGAIN_N
def _swim_exit(i, b, now, why, bad=(), land=None):
    if not bad: bad = (swim_mem.get(i) or {}).get("bad") or ()   # v59z95
    if land is None:
        land = _swim_land(i, b, now, bad)
        if SWIMAGAIN_ON and land is not None and "escape" not in why and _swim_failed(i, b, land, now):   # s8t490 SWIMAGAIN
            m_ = swim_mem.setdefault(i, dict(bad=[], o=(b["x"], b["z"]), t=now)); m_["t"] = now; bad = m_["bad"] = (list(m_["bad"]) + [land])[-12:]; ctx.inc("swim_again")
            try: NAV.note_exit(land[0], land[1], False)
            except Exception: ctx.inc("swim_note_exc")
            if ctx.rn("swim_again") <= 40: ctx.log(f"SWIMAGAIN bot{i} at ({b['x']:.1f},{b['z']:.1f}) back in the water {swim_again[i]['n'] - 1} times at the exit ({land[0]:.1f},{land[1]:.1f}) - that bank cannot be climbed, another one")
            swim_again.pop(i, None); land = _swim_land(i, b, now, bad)
    if land is None: ctx.inc("swim_exit_noland"); return None
    p_ = ctx.plan[i] = dict(state="MOVE", target=_swim_target(b, land), land=land, t0=now, why=f"swim exit: {why}", swim_exit=True, bad=list(bad), prog=[now, b["x"], b["z"]])
    ctx.inc("swim_exit_plan"); _swim_aim(i, b, p_); _swim_lane(i, b, p_)   # s8t440: round a wall; v59z225: an exit in the water climbs out where the building map shows a way up (CLIMB POINTS)
    xn_ = sum(len(q_) for q_ in _swim_xmem_add(i, now, b["x"], b["z"], bad)) if SWIM_XMEM else 0   # s8t361 SWIMEXITMEM: the remembered stalls the land search left out too (review: not those already in bad)
    if ctx.stats.get("swim_log", 0) < 120: ctx.inc("swim_log"); ctx.log(f"SWIM bot{i} at ({b['x']:.1f},{b['z']:.1f}) {why} -> land ({land[0]:.1f},{land[1]:.1f}) {math.hypot(land[0] - b['x'], land[1] - b['z']):.0f} m, {len(bad)} exits excluded" + (f" (+ {xn_} remembered stalls)" if xn_ else ""))
    return p_

SWIM_DANGER_S = 0.5   # [D] v59z27: how often a swimmer checks perception.danger
SWIM_ESC_N, SWIM_ESC_STUCK_M, SWIM_ESC_M = 3, 8.0, 25.0   # [D] v59z51 swim escape
swim_dchk = {}
def _swim_route_on_deck(b):
    """v59z95: the 2D route of this swimmer would start on a deck: he is in a deck cell, or in a blocked cell (the deck's rim) whose nearest
    open cell - what nav.open_k hands the route code - is a deck cell [D; never seen in a log]"""
    k = NAV._k(b["x"], b["z"])
    if k in NAV.deck: return True
    if k is not None and not NAV.grid[k]: return False
    k = NAV.open_k(b["x"], b["z"])
    if k is None: k = NAV.open_k(b["x"], b["z"], navmod.OPEN_FAR_R)
    if k is not None and k in NAV.deck: ctx.inc("swim_rim_deck"); return True
    return False

def _trail_step(i, b, pl, now, swims):
    """s8t436 FOLLOWSWIM (rule at cmdsupport.FOLLOWSWIM_ON): a follower goes along the player's own footsteps while a swum stretch lies ahead -> True = driven this tick"""
    g_ = commander.trail_goal(i, b, now, swims) if commander is not None and hasattr(commander, "trail_goal") and not (pl and (pl.get("state") == "BOARD" or pl.get("climb") or pl.get("bld"))) else None
    if g_ is not None and swims and pl and pl.get("swim_exit") and "deep water" in str(pl.get("why")): g_ = None   # the water hurts soon (hazards.py): out first
    if g_ is None:
        if pl and pl.get("trail"): release(i); ctx.plan.pop(i, None)
        return False
    if not (pl and pl.get("trail")):
        if pl: release(i)
        pl = ctx.plan[i] = dict(state="MOVE", target=g_[:2], t0=now, why="follows the player through the water", trail=True); swim_prog.pop(i, None); ctx.inc("follow_swim")
        if ctx.rn("follow_swim") <= 60: ctx.log(f"FOLLOWSWIM bot{i} at ({b['x']:.0f},{b['z']:.0f}) {'swims' if swims else 'goes'} after the player -> ({g_[0]:.0f},{g_[1]:.0f})")
    pl["target"] = g_[:2]; pl["t0"] = now; ctx.inc("follow_swim_ticks")
    if g_[2]: ctx.send(f"ctl {i} 0 0 {CTL_MS}")
    else: mover.step(i, b, pl, now)
    return True
def swim_step(i, b, pl, now):
    ctx.inc("swim_ticks")
    m_ = swim_mem.get(i)
    if m_ is not None:
        if now - m_["t"] > SWIM_MEM_S: swim_mem.pop(i, None); ctx.inc("swim_mem_drop")
        else: m_["t"] = now
    if _trail_step(i, b, pl, now, True): return   # s8t436 FOLLOWSWIM: in the player's footsteps
    pl = ctx.plan.get(i)
    if pl and pl.get("state") in ("OBJ", "OBJHOLD") and pl.get("cp"): swim_cp[i] = (pl["cp"], now)   # s8t440 SWIMSHORE
    sub_ = getattr(getattr(crew, "naval", None), "sub", None) if (CREW_ON and VEH_ON) else None
    if sub_ is not None:   # v59z60 (sim: 28 bots spawned on the subs' decks stood at water level and swam ashore - 0 boarded): a bot on / beside
        # an own empty sub boards it (its deck sits low in the water: the walking code calls such a bot a swimmer) [D]
        if pl and pl.get("state") == "BOARD" and sub_.is_sub(veh.v.get(pl.get("root"))): crew.board_step(i, b, pl, now); ctx.inc("swim_sub_board"); return
        if (pl is None or pl.get("swim_exit")) and sub_.free_near(i, b) and crew.want_board(i, b, None, now, ab.controlled): ctx.inc("swim_sub_take"); return
    if CREW_ON and VEH_ON and pl and pl.get("state") == "BOARD" and pl.get("shore_craft"):   # v59z160 (sim Mimoyecques s8t244: 24 walks to the island
        # Lcvp went off the quay into the water and the swim rules took them - 0 boarded): a bot swimming to a landing craft it is boarding keeps that plan
        crew.board_step(i, b, pl, now); ctx.inc("swim_shore_board"); return
    if CREW_ON and VEH_ON and pl and pl.get("state") == "BOARD" and crew.float_board(i, b, pl): crew.board_step(i, b, pl, now); ctx.inc("swim_float_board"); return   # s8t504 FLOATPLANE (rules at crew.FLOATPLANE_ON)
    # v59z27 (USER 2026-11-06: 'if the AI is getting shot, it should head for the nearest land mass instantly so it can engage as soon as
    # possible'): a swimmer in danger (perception.danger: hit, targeted or shot at) drops its plan and swims to the nearest land at once
    if not (pl and pl.get("swim_exit")) and now - swim_dchk.get(i, -1e9) >= SWIM_DANGER_S:
        swim_dchk[i] = now; dg_ = perc.danger(i, b, now, hits)
        if dg_:
            ctx.inc("swim_danger_exit"); swim_prog.pop(i, None)
            if pl: release(i); ctx.plan.pop(i, None)
            pl = _swim_exit(i, b, now, f"under fire ({dg_})")
            if pl is None: return
    if pl and pl.get("swim_exit") and pl.get("ride_cp") and CREW_ON and VEH_ON and now - pl.get("t0", now) > 1.0 and crew.swim_board(i, b, dict(state="OBJ", cp=pl["ride_cp"]), now):
        # v59z219 (FACT [V Mimoyecques 23:51:24-23:53]: 64 of 81 'exit stalled' lines at the island's quay (921-1020,1485-1506) - men on their way 'to land,
        # waits for a ride' swam past free craft: swim_board refuses a swim-exit plan): the ride is asked for on the way too
        swim_prog.pop(i, None); ctx.inc("swim_exit_ride"); crew.board_step(i, b, ctx.plan[i], now); return
    if pl and pl.get("swim_exit"):
        nh_ = getattr(crew, "naval", None) if (CREW_ON and VEH_ON) else None   # s8t466 SWIMHULL (rules at naval.HULL_SWIM_ON): the rules below see the real target
        if nh_ is not None: nh_.hull_restore(pl)
        if not pl.get("sx_aimed"): _swim_aim(i, b, pl)   # v59z225: plans made elsewhere (hazards.py 55 s exit, pocket.py) aim at the climb point too (CLIMB POINTS)
        if pl.get("sx_via") and math.hypot(pl["target"][0] - b["x"], pl["target"][1] - b["z"]) < SWIM_VIA_M:   # v59z225: at the approach point -> up the climb
            pl["target"] = pl["sx_climb"]; pl["sx_via"] = False; pl["prog"] = [now, b["x"], b["z"]]; ctx.inc("swim_climb_via")
        if not pl.get("sx_laned") or (pl.get("sx_lane") and math.hypot(pl["target"][0] - b["x"], pl["target"][1] - b["z"]) < SWIM_LANE_M):   # s8t440 SWIMSHORE: plans made elsewhere too; at a bend -> the next leg
            o_ = pl["target"]; _swim_lane(i, b, pl)
            if pl["target"] != o_: pl["prog"] = [now, b["x"], b["z"]]
        if nh_ is not None: nh_.hull_apply(i, b, pl, now)   # s8t466 SWIMHULL: a ship's hull in the way -> steer its next leg
        pr = pl.get("prog") or [now, b["x"], b["z"]]; pl["prog"] = pr
        slow_ = False
        if SWIM_SLOW:   # s8t348: sliding along a hull = moving, yet no nearer (rule at SWIM_SLOW)
            tg_ = (round(pl["target"][0], 2), round(pl["target"][1], 2)); dd_ = math.hypot(tg_[0] - b["x"], tg_[1] - b["z"]); dq_ = pl.get("dprog")
            if dq_ is None or dq_[2] != tg_ or getattr(ctx, "frozen", False): pl["dprog"] = [now, dd_, tg_]
            elif now - dq_[0] >= SWIM_SLOW_S:
                if dd_ > SWIM_SLOW_NEAR_M and dq_[1] - dd_ < SWIM_SLOW_MPS * (now - dq_[0]):
                    slow_ = True; ctx.inc("swim_exit_slow")
                    if ctx.rn("swim_exit_slow") <= 30: ctx.log(f"SWIM bot{i} at ({b['x']:.1f},{b['z']:.1f}) {dd_:.0f} m from its exit, only {dq_[1] - dd_:.1f} m nearer in {now - dq_[0]:.0f} s - slides along something: that exit is dropped")
                pl["dprog"] = [now, dd_, tg_]
        if (math.hypot(b["x"] - pr[1], b["z"] - pr[2]) >= SWIM_STALL_M or getattr(ctx, "frozen", False)) and not slow_: pl["prog"] = [now, b["x"], b["z"]]   # s8t338: + frozen world (no exit marked bad)
        elif slow_ or now - pr[0] > SWIM_STALL_S or math.hypot(pl["target"][0] - b["x"], pl["target"][1] - b["z"]) < 1.0:
            if nh_ is not None: nh_.hull_restore(pl)   # s8t466 SWIMHULL: a stall is booked on the real exit, never on a hull leg
            if SWIM_ON and not slow_ and now - pr[0] <= SWIM_STALL_S and _swim_on(i, b, pl, now): mover.step(i, b, pl, now); return   # v59z227: at a wet exit point, still swimming - on to the dry land behind it (WET EXIT PUSH-ON)
            m_ = swim_mem.get(i)
            if m_ is None: m_ = swim_mem[i] = dict(bad=[], o=(b["x"], b["z"]), t=now)
            ctx.inc("swim_exit_stall"); bad = m_["bad"] = (m_["bad"] + [pl.get("land") or pl["target"]])[-12:]
            if "escape" not in str(pl.get("why")) and not slow_:   # v59z186: a stalled exit target is learned (escape bearings are not exits); s8t348: a slow one is not (only this man drops it)
                try: NAV.note_exit((pl.get("land") or pl["target"])[0], (pl.get("land") or pl["target"])[1], False)
                except Exception: ctx.inc("swim_note_exc")
                lx_ = pl.get("land") or pl["target"]   # v59z225: the team keeps it when the man got there and it is no climb point (TEAM STALL MEMORY)
                if not pl.get("sx_climb") and min(math.hypot(b["x"] - lx_[0], b["z"] - lx_[1]), math.hypot(b["x"] - pl["target"][0], b["z"] - pl["target"][1])) <= SWIM_TEAM_NEAR_M: _swim_team_note(i, lx_[0], lx_[1], now)
            if SWIM_XMEM and "escape" not in str(pl.get("why")):   # s8t361 SWIMEXITMEM: kept for him across plans; for the team at 2+ men (rules at SWIM_XMEM)
                xl_ = pl.get("land") or pl["target"]
                _swim_xmem_note(i, xl_[0], xl_[1], now, not slow_ and not pl.get("sx_climb") and min(math.hypot(b["x"] - xl_[0], b["z"] - xl_[1]), math.hypot(b["x"] - pl["target"][0], b["z"] - pl["target"][1])) <= SWIM_TEAM_NEAR_M)
            o_ = m_["o"]
            if len(bad) >= SWIM_ESC_N and (slow_ or math.hypot(b["x"] - o_[0], b["z"] - o_[1]) < SWIM_ESC_STUCK_M):   # s8t348: a slow man may have slid far from where he began
                # v59z51 (s8t91 / s8t95 FACT [V log]: Enterprise gunners left their guns when the carrier burned (13-17 % hp), stood at deck level
                # y 49.5 (water 50.0) and 'exit stalled' 25x at ONE spot for 100+ s - every exit was the same land 490-510 m away, through the hull):
                # after SWIM_ESC_N stalls within SWIM_ESC_STUCK_M of where they began, swim SWIM_ESC_M toward a new compass bearing each time [D]
                ke_ = m_.get("esc", 0); m_["esc"] = ke_ + 1   # review s8t348: own count - the bad list stops at 12, so its length froze the bearing (405 deg)
                a_ = math.radians(45.0 * ke_ + (0.0 if i % 2 else 22.5)); tx_, tz_ = b["x"] + SWIM_ESC_M * math.sin(a_), b["z"] + SWIM_ESC_M * math.cos(a_)
                pl = ctx.plan[i] = dict(state="MOVE", target=(tx_, tz_), land=(tx_, tz_), t0=now, why=f"swim exit: escape {math.degrees(a_):.0f} deg ({len(bad)} stalls)", swim_exit=True, bad=bad[-12:], prog=[now, b["x"], b["z"]], stall_o=o_, ride_cp=pl.get("ride_cp"))
                ctx.inc("swim_escape")
                if ctx.stats.get("swim_log", 0) < 120: ctx.inc("swim_log"); ctx.log(f"SWIM bot{i} at ({b['x']:.1f},{b['z']:.1f}) stuck after {len(bad)} stalls - escape toward {math.degrees(a_):.0f} deg, {SWIM_ESC_M:.0f} m")
            else:
                rc_ = pl.get("ride_cp")
                pl = _swim_exit(i, b, now, f"exit stalled ({len(bad)})", bad)
                if pl is None: return
                pl["stall_o"] = o_
                if rc_: pl["ride_cp"] = rc_   # v59z219
        mover.step(i, b, pl, now); return
    if pl and pl.get("state") in ("OBJ", "OBJHOLD") and getattr(NAV, "deck", None) and _swim_route_on_deck(b):
        # v59z91: swimming UNDER a deck - the 2D route there is the deck's, not the swimmer's -> out to the nearest land beside it
        # (v59z95: also from a rim cell beside the deck, where the route would start on the nearest open cell = a deck cell)
        ctx.inc("swim_under_deck"); swim_prog.pop(i, None); release(i)
        if _swim_exit(i, b, now, "under a deck") is not None: return
        pl = ctx.plan.get(i)
    if pl and pl.get("state") == "OBJHOLD":   # v59z101: a swimmer never holds (rule at HOLD_UNREACH_M)
        c_ = NAV.cps.get(pl.get("cp")) if NAV is not None else None
        if c_ is None or math.hypot(c_[0] - b["x"], c_[1] - b["z"]) > c_[2] + _holdmod.OUT_ARRIVE_M + 2.0:   # beyond the widest 'arrived' distance (else: arrive -> hold -> travel every tick, sim bot26)
            ctx.inc("swim_hold_to_obj"); hold_unreach[i] = now
            if pl.get("defpos"): hold_wet[i] = (pl["defpos"][0], pl["defpos"][1], now)   # v59z114 (a player's order is not refused): this position is across water for this bot (HOLD_WET_S)
            if ctx.rn("swim_hold_to_obj") <= 40: ctx.log(f"SWIM bot{i} at ({b['x']:.1f},{b['z']:.1f}) was holding for {pl.get('cp')} ({pl.get('dp_src') or pl.get('why')}) in the water -> travels to the point, squad position ignored {HOLD_UNREACH_S:.0f} s")
            try: holds.drop(i)
            except Exception: pass
            release(i); ctx.plan.pop(i, None); pl = None
    if CREW_ON and VEH_ON and pl and pl.get("state") == "OBJ" and crew.swim_board(i, b, pl, now):
        # v59z166 (USER 'Check bot9 swim', facts at crew.swim_board): a swimmer whose crossing is still long takes an own landing craft at rest
        # instead of swimming the sea; the plan is kept by the shore-craft rule above from the next tick on
        swim_prog.pop(i, None); crew.board_step(i, b, ctx.plan[i], now); ctx.inc("swim_shore_board"); return
    sw_ = crew.swim_wet(i, b, pl, now) if (CREW_ON and VEH_ON) else None
    if sw_ is not None:   # v59z185 (USER 16:50 test, facts at crew.swim_wet): a sea crossing is not swum while the team has a ride - back to the nearest land
        # v59z192: the plan is dropped only when a land point exists - with none the swimmer keeps its travel plan (before: dropped, the
        # objective re-made it, dropped again next tick - the swimmer never moved; see SWIM_NOLAND_S)
        bad_ = (swim_mem.get(i) or {}).get("bad") or ()
        rj_ = crew.wet_rejoin(i, sw_[0], b["x"], b["z"], now, list(bad_) + (_swim_xmem_ex(i, now, b["x"], b["z"], team=False) if SWIM_XMEM else []))   # s8t365 WETREJOIN (crew.WETREJOIN_ON): slid off a dry route -> back onto it
        land_ = rj_ if rj_ is not None else _swim_land(i, b, now, bad_)
        if land_ is not None:
            swim_prog.pop(i, None); release(i); ctx.plan.pop(i, None)
            px_ = _swim_exit(i, b, now, (f"slid off the dry route to {sw_[0]} - back onto it {math.hypot(land_[0] - b['x'], land_[1] - b['z']):.0f} m off" if rj_ is not None else
                                         f"the way to {sw_[0]} crosses {sw_[1]:.0f} m of deep water - to land, waits for a ride"), land=land_)
            if px_ is not None:
                if rj_ is None: px_["ride_cp"] = sw_[0]
                else: px_["rejoin"] = True   # s8t365 WETREJOIN: no ride wait - his dry walk goes on from there
                return
            pl = None
        else: ctx.inc("swim_wet_noland")
    if pl and pl.get("state") in ("OBJ", "OBJHOLD"):
        sp = swim_prog.get(i); net_ = swimnet.stalled(ctx, i, b, now)   # s8t498 SWIMNET
        if net_ and sp is not None: sp = [now - swimnet.NET_S, b["x"], b["z"]]
        if sp is None or math.hypot(b["x"] - sp[1], b["z"] - sp[2]) >= SWIM_STALL_M: swim_prog[i] = [now, b["x"], b["z"]]
        elif now - sp[0] > 2.0 * SWIM_STALL_S:
            swim_prog.pop(i, None); ctx.inc("swim_obj_stall"); swim_link(i, b, pl, now); release(i)
            if _swim_exit(i, b, now, f"no progress for {now - sp[0]:.0f} s while travelling ({pl.get('state')}{', slot' if pl.get('slot') else ''}{', ' + str(pl.get('dp_src')) if pl.get('dp_src') else ''})") is not None: return
        objective_step(i, b, ctx.plan.get(i), now); ctx.inc("swim_obj"); return
    if pl: release(i); ctx.plan.pop(i, None); ctx.inc("swim_drop_" + str(pl.get("state")).lower())
    objective_step(i, b, None, now)
    if (ctx.plan.get(i) or {}).get("state") not in ("OBJ", "OBJHOLD"):
        px_ = _swim_exit(i, b, now, "no objective")
        if px_ is not None and SWIM_SLOW and CREW_ON and VEH_ON and not px_.get("ride_cp"):   # s8t348: own landing craft at rest are asked for on the way (rule at SWIM_SLOW)
            try: rc_ = _swim_ride_cp(i, b)
            except Exception: rc_ = None; ctx.inc("swim_ride_cp_exc")
            if rc_: px_["ride_cp"] = rc_; ctx.inc("swim_ride_cp_noobj")

def _swim_ride_cp(i, b):
    """s8t348: the point a 'no objective' swimmer asks a ride to - his last objective, else the nearest point his team does not hold (that it may take)"""
    cps_ = crew.cp_list() or {}
    cp_ = (ctx.__dict__.get("last_obj") or {}).get(i)
    if cp_ in cps_: return cp_
    t_ = crew.team(i); own_ = crew.cps.owner if getattr(crew, "cps", None) is not None else {}; only_ = getattr(ctx, "cp_only", None) or {}
    foe_ = [(math.hypot(c[0] - b["x"], c[1] - b["z"]), n) for n, c in cps_.items()
            if own_.get(n) != t_ and (crew.capturable is None or n in crew.capturable) and only_.get(n) in (None, 0, t_)]
    return min(foe_)[1] if foe_ else None

# v58n CLIMB TEST (USER 2026-11-03 approved: 'test whether bots can walk 30-40 deg slopes before opening them in the walking map'). The game's
# infantry search map has maxSlope 30 (AIpathFinding.con) -> our walking map blocks steeper cells. climbtest.txt (optional 'level <key>' line,
# then 'x0 z0 x1 z1' per segment, # comments): per segment the nearest free controlled on-foot bot walks to x0 z0 (normal planner), then is
# driven straight to x1 z1 (DLL mv + ctl turn, no pathmap). CLIMB lines every 1 s; end = reached (< CLIMB_ARRIVE_M) / stalled (< CLIMB_STALL_M
# in CLIMB_STALL_S) / timeout / died / walk timeout. Test bots skip fights, yields and boarding. A segment gets up to CLIMB_TRIES bots. [D]
CLIMB_ARRIVE_M, CLIMB_STALL_M, CLIMB_STALL_S, CLIMB_MAX_S, CLIMB_WALK_MAX_S, CLIMB_TRIES, CLIMB_PICK_M, CLIMB_ASTAR_EXP = 2.0, 0.5, 5.0, 60.0, 120.0, 2, 120.0, 40000
CLIMB_SEGS = []; CLIMB_RT = set(); climb = {}; climb_used = set(); climb_seg = {}   # seg index -> [tries, done]
try:
    _ct = _sw.rows("climbtest")
    _lv = [l_[1] for l_ in _ct if l_[0].lower() == "level" and len(l_) > 1]
    if not _lv or _lv[0].lower() == str(LEVEL).lower():
        _cs = [l_ for l_ in _ct if l_[0].lower() != "level" and len(l_) >= 4]
        CLIMB_SEGS = [tuple(float(v_) for v_ in l_[:4]) for l_ in _cs]
        CLIMB_RT = {k_ for k_, l_ in enumerate(_cs) if len(l_) > 4 and l_[4].lower() == "rt"}   # v59v: 'rt' = round trip (there, then back)
except (OSError, ValueError): CLIMB_SEGS = []; CLIMB_RT = set()

def _climb_free(i, b):
    return (b.get("kind") == 2 and b.get("x") is not None and ab.controlled(i) and b.get("veh") in (None, "0x00000000", "0") and b.get("seated") != 1
            and b.get("bseat") != 1 and i not in mg_gun and i not in gunuse.walk and i not in ctx.pending and i not in climb and i not in climb_used
            and hits.team.get(i) in (1, 2) and not veh_gunner(i, b) and (ctx.plan.get(i) or {}).get("state") not in ("BOARD", "HEAL", "HEALGO")
            and not (NAV is not None and getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b.get("y"))))

def climb_pass(now):
    if not CLIMB_SEGS or now - T_START < 20.0: return
    for s_, (x0, z0, x1, z1) in enumerate(CLIMB_SEGS):
        st_ = climb_seg.setdefault(s_, [0, False])
        if st_[1] or st_[0] >= CLIMB_TRIES or any(c_["s"] == s_ for c_ in climb.values()): continue
        cand = sorted((math.hypot(b["x"] - x0, b["z"] - z0), i) for i, b in ctx.bots.items() if _climb_free(i, b))
        if not cand or cand[0][0] > CLIMB_PICK_M: continue   # wait until a free bot passes within CLIMB_PICK_M of the start
        d_, i = cand[0]; b = ctx.bots[i]
        p_ = NAV.astar_xz(b["x"], b["z"], x0, z0, max_exp=CLIMB_ASTAR_EXP) if NAV is not None else None
        if not p_:   # this bot cannot reach the start on the walking map -> never again; one A* per tick
            climb_used.add(i); ctx.inc("climb_nopath"); ctx.log(f"CLIMB bot{i} seg {s_}: no walking path to the start from ({b['x']:.1f},{b['z']:.1f}) {d_:.0f} m"); return
        st_[0] += 1
        if i in ctx.plan: release(i); ctx.plan.pop(i, None)
        climb[i] = dict(s=s_, sol=b.get("sol"), phase="walk", t0=now, t1=None, prog=None, y0=None, ymax=None, last=None)
        ctx.plan[i] = dict(state="MOVE", target=p_[0], t0=now, why=f"CLIMB test walk seg {s_}", climb=True, goal=(x0, z0), path=p_)
        ctx.set_pose(i, "stand"); ctx.inc("climb_assigned")
        ctx.log(f"CLIMB bot{i} t{hits.team.get(i)} seg {s_} ({x0:.1f},{z0:.1f})->({x1:.1f},{z1:.1f}) chosen, {d_:.0f} m from the start, path {len(p_)} points (try {st_[0]})")
        return

def _climb_end(i, b, c, why, now):
    x0, z0, x1, z1 = CLIMB_SEGS[c["s"]]
    if c.get("leg") == 2: x0, z0, x1, z1 = x1, z1, x0, z0
    L = math.hypot(x1 - x0, z1 - z0) or 1.0
    fr = ((b["x"] - x0) * (x1 - x0) + (b["z"] - z0) * (z1 - z0)) / (L * L) if b.get("x") is not None else 0.0
    ctx.log(f"CLIMB end bot{i} seg {c['s']}: {why} at ({b.get('x', 0):.1f},{b.get('y', 0):.1f},{b.get('z', 0):.1f}) along {100 * fr:.0f}% of {L:.1f} m, "
            f"y {c['y0'] if c['y0'] is None else round(c['y0'], 1)} -> max {c['ymax'] if c['ymax'] is None else round(c['ymax'], 1)}, "
            f"climb {(now - c['t1']) if c['t1'] else 0:.1f} s, total {now - c['t0']:.1f} s" + (f" (leg {c['leg']} of 2)" if c.get("leg") else ""))
    ctx.inc("climb_" + why.split()[0])
    if c.get("leg") == 1 and why.split()[0] in ("reached", "stalled", "timeout"):   # v59v round trip: drive back from where leg 1 ended
        c.update(leg=2, t1=now, prog=[now, b["x"], b["z"]], y0=b.get("y"), ymax=b.get("y"), last=[now, b["x"], b["z"]])
        ctx.log(f"CLIMB back bot{i} seg {c['s']} from ({b['x']:.1f},{b.get('y', 0):.1f},{b['z']:.1f}) to ({x0:.1f},{z0:.1f})"); return
    if why.split()[0] in ("reached", "stalled", "timeout"): climb_seg[c["s"]][1] = True   # a real climb result (walk timeout / died -> next bot)
    climb.pop(i, None); climb_used.add(i); mv_stop(i); ctx.send(f"mv {i} 0 0 0 0"); release(i, now); ctx.plan.pop(i, None)

# v59v DECK GUARD (USER s8t26 screenshot: 'Cassino - bots stuck running into the bridge'). FACTS s8t26: bots 31/35/37 ran into the west
# parapet of stonebridge_sml_M1 (564.4, 76.9, 832.7) at x 559.7, body y 86 over terrain 66.2 (a 19 m deep ravine whose floor is OPEN in the
# walking map), 100 STUCKPOS lines, 'pathmap blocked ahead 00000'; bot35 was crossing on the building graph (BLD link 262, NAV3D PRE plan over
# the deck) when GFLANK replaced the plan at 00:04:11 -> the 2D steering aimed west at (480.5, 822.5), through the parapet. The deck IS in
# nav_bld.bin (component 9699 nodes, 155 entry nodes). Only objective_step and building walks ran nav3d; every other state steered in 2D.
# RULE [D]: a ground bot more than DECK_AGL above the terrain, over an OPEN 2D cell (building storeys stand over blocked cells - window holds
# are left alone), standing on a building-graph node, whose plan is not OBJ / OBJHOLD (those run nav3d) or a building walk, walks along the
# graph to the entry node of its piece nearest (bot -> entry -> plan target, straight lines) first; its own plan resumes on the ground.
DECK_AGL, DECK_MAX_S, DECK_COOL_S = 2.5, 40.0, 15.0
DECK_NO_S = 2.0   # [D] v59z223: no way off the deck on the building map for this long -> the state's own movement again
DECK_WET_EXIT_M = 0.5      # [D] v59z167 deck_guard: an exit node more than this below the water level is under water (not an exit)
deck_st = {}; deck_cool = {}
# v59z90 LONG DECKS (USER Market Garden test s8t161: 'Bot INF are not crossing the bridge'). FACTS [V s8t161 log, 8.2 min]: the Arnhem bridge
# deck (Ironbrdg1_m1, z 950-1231, 281 m) is OPEN in the game's infantry map over its whole length and it is ONE building-graph piece (79554
# nodes, 228 entry nodes). Of the infantry on the deck (NAV3D 'in' lines at x 1170-1205) 115 were at z 950-1000, 38 at 1000-1050, 7 beyond.
#  (a) travel (OBJ): nav3d.active takes every bot more than ENTER_AGL above the terrain and plans 'PRE EXIT' to the NEAREST ground exit - 90
#      times, the north end; after an exit nav3d stays off REENTER_S 15 s, in which the 2D route carried the bot ~67 m onto the deck, then the
#      next 'PRE EXIT 268 nodes ... 67.8 m' took it back (bot55 14:50:20 at z 1019.6; bot58 14:44:21 at z 1020.5);
#  (b) every other state: this guard walked the bot to the entry 'nearest (bot -> entry -> plan target, straight lines)': 119 times, 99 of them
#      to an entry north of z 1000, most with no plan target (NOCOVER 31, WIN 26, HEALGO 15, FSEARCH 11, FIGHT 7).
# RULES [D]:
#  (a) DECK ROUTE: a travelling bot on a deck node over an OPEN 2D cell whose next 2D waypoint also has a deck node at its own level
#      (+- DECK_ROUTE_DY) stays on the 2D route - the deck goes on where the game's own map says walk (_deck_route; nav3d as before when the
#      route leaves the deck: a roof, a balcony, the Cassino parapet case);
#  (b) the guard leaves alone: a plan that shoots / waits in place and has no move target (DECK_STAY), and a plan whose target lies on the
#      deck at the bot's level (2D steering along the deck); otherwise the entry is chosen by walking distance - bot -> entry straight, entry ->
#      target estimated from the control points' walking-distance fields (|d(cp, entry) - d(cp, target)| is a lower bound of the walk between
#      them, the straight line another: the larger one) - or, with no target, entry -> the bot's objective. A river between an entry and the
#      target now counts; component / entry lists are cached per piece.
DECK_ROUTE_S, DECK_ROUTE_DY, DECK_STAY_S = 0.5, 2.0, 2.0
DECK_STAY = ("FIGHT", "HOLD", "NOCOVER", "UNDERFIRE", "GREN", "HEAL", "FSEARCH")
deck_rt = {}; deck_ent = {}

def _deck_target(pl):
    t_ = pl.get("goal") or pl.get("target")
    if t_ is None and pl.get("tj") is not None:   # v59z90: a medic's patient (HEALGO)
        bj_ = ctx.bots.get(pl["tj"])
        if bj_ and bj_.get("x") is not None: return (bj_["x"], bj_["z"])
    if t_ is None and pl.get("cp") and NAV is not None: t_ = NAV.cps.get(pl["cp"])
    # v59z95 (FACT [V Market Garden test 4 log + code]: 41 of 56 'DECK botN WIN on a deck' lines chose the entry at the FAR end - bot32 at
    # (1185.1,1211.9), 5 m from the north end of the iron bridge, 'entry (1183.8,952.8) 259 m + est. 913 m walk toward (1179,40)'; a window
    # plan's goal is (x, y, z) and this function handed on (x, y): the window at z 1171 on the deck was read as z 40, south of the whole map
    # (USER: 'bots will get near the allied side of the end of the bridge, and then turn around and run to the opposite side')): a
    # 3-value goal / target is (x, y, z)
    return ((t_[0], t_[2]) if len(t_) >= 3 else (t_[0], t_[1])) if t_ else None

# s8t486 DECKONWARD (USER 2026-12-20 20:31 FH Alpenfestung: men 'running backwards' on the first bridge). FACTS [V bf42brain.log]: 24 'NAV3D botN in' on its
# deck, most at z 448-449 ('PRE EXIT 70 nodes -> 1 points 19.2 m from (1192.9,29.1,448.8) | (1188.25,29.86,431.50)' = back to the south end), 'out
# (deckroute)' 0-2 s later at z 442. Cause [V code]: from the middle of the deck the 2D route's next waypoint is already the ground past the north end;
# _deck_route asked for a building-map node beside that waypoint at the deck's height, found none and gave the man to nav3d, whose nearest exit was
# behind him. RULE [D] (switch deckonward): on a deck the walking map itself knows (NAV.deck, his feet at its height) the 2D route goes on whenever its
# next waypoint is in a clear line - the deck's sides are walls on that map, so the line leaves by the end. 0 = as before
DECKONWARD_ON = _flag("deckonward", True)
from brainlib import deckrun
def _deckrun_step(i, b, pl, now, sv_h, sees_enemy):
    """s8t486 DECKRUN (rules at brainlib/deckrun.py) -> True: this bot runs across a short bridge this tick, nothing else"""
    if NAV is None or b.get("seated") == 1 or b.get("veh") not in (None, "0x00000000", "0") or i in mg_gun or i in gunuse.walk or i in climb or i in ctx.pending \
            or (deckrun.at(NAV, b["x"], b["z"], b.get("y")) is None and i not in deckrun.runs):
        if pl and pl.get("drun"): mv_stop(i); ctx.plan.pop(i, None)
        return False
    if NAV.under_deck(b["x"], b["z"], b["y"]) or (getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b["y"])): return False
    nr_ = None
    if sees_enemy:
        o_ = perc._obj(sv_h[0]); nr_ = math.hypot(o_["x"] - b["x"], o_["z"] - b["z"]) if o_ and o_.get("x") is not None else None
    r = deckrun.decide(i, b, pl, now, NAV, nr_, (ctx.__dict__.get("last_obj") or {}).get(i), ordered=bool(commander is not None and commander.ordered(i, now)), in3d=NAV3D and i in nav3d.st, inc=ctx.inc)
    if r is None:
        if pl and pl.get("drun"): mv_stop(i); ctx.plan.pop(i, None)   # across (or an enemy close): the usual rules plan anew from here
        return False
    if b.get("pose") in (1, 2): ctx.set_pose(i, "stand"); ctx.inc("deckrun_stand")
    if NAV3D and i in nav3d.st: nav3d.leave(i, now, "deckrun")
    if _deckedge_step(i, b, now): _driven(i); return True
    if r == "OBJ": objective_step(i, b, pl, now); return True
    if not (pl and pl.get("drun")):
        ctx.inc("deckrun_from_" + str((pl or {}).get("state") or "none").lower())
        if ctx.rn("deckrun_log") < 60: ctx.inc("deckrun_log"); ctx.log(f"DECKRUN bot{i} ({(pl or {}).get('state')}) at ({b['x']:.1f},{b['z']:.1f}) on a bridge -> runs on to its end ({r[0]:.0f},{r[1]:.0f})")
        if pl: ctx.send(f"aim {i} 0 0 0 0"); fighter.stand(i)   # no release(): its STAND_UP_S wait would stop him on the deck
        pl = ctx.plan[i] = dict(state="MOVE", target=r, t0=now, why="across the bridge", drun=True)
    pl["target"] = r; mover.step(i, b, pl, now); _driven(i); return True

def _deck_route(i, b, pl, now):
    """v59z90 rule (a) -> True: stay on the 2D route (the deck goes on along it)"""
    if nav3d.pg is None or NAV is None or b.get("terr") is None or b.get("y") is None: return False
    # v59z100 (USER Market Garden test 6: 'axis bots still ... start crossing a bridge and inexplicably turning around and running back'. FACT
    # [V test 6 log]: bot56, squad leader, on the iron bridge deck at (1189,1020) heading south for the church (423 m to go), took a window spot
    # on the deck 16:55:06 ('NAV3D bot56 in' - the 3D map walked it the 5.9 m), the threat was gone 0.1 s later, and its next step was 'NAV3D
    # bot56 PRE EXIT 268 nodes -> 2 points 66.8 m ... (1183.75,39.11,952.75)': the NEAREST ground exit, the north end it had come from. It ran
    # north to z 960 ('DECK bot56 off the deck' 16:55:22) and was back at z 1138 at 16:56:02 - a minute lost. This function returned False
    # for every bot already in nav3d's hands, so the rule 'the deck goes on along the 2D route' (v59z90) never applied after a window spot,
    # a fight or a heal on the deck): a bot nav3d holds is checked too, on a deck the walking map knows (NAV.deck cell under it AND under
    # its next waypoint) - nav3d lets go and the 2D route is followed
    in3_ = i in nav3d.st; dk_ = getattr(NAV, "deck", None) or {}
    if in3_ and (pl.get("state") != "OBJ" or not dk_): return False
    if b["y"] - b["terr"] <= nav3d_mod.ENTER_AGL: return False
    if (getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b["y"])) or NAV.under_deck(b["x"], b["z"], b["y"]): return False   # v59z91: a swimmer / a man under the deck is not ON it (s8t162: the DECKROUTE lines were swimmers at y 23.5)
    c_ = deck_rt.get(i)
    if c_ is not None and now - c_[0] < DECK_ROUTE_S and not in3_: return c_[1]
    ok = False; kc = NAV._k(b["x"], b["z"]); cp_ = pl.get("cp")
    if DECKONWARD_ON and kc is not None and not NAV.grid[kc] and cp_ in NAV.cps and kc in dk_ and abs(b["y"] - nav3d_mod.FOOT_UP - dk_[kc]) < 1.5:
        wl0_ = NAV.wlink; w_ = NAV.waypoint(cp_, b["x"], b["z"]); NAV.wlink = wl0_
        if w_ is not None and math.hypot(w_[0] - b["x"], w_[1] - b["z"]) > 1.0 and NAV._clear(b["x"], b["z"], w_[0], w_[1], 0.0):
            if in3_: nav3d.leave(i, now, "deckonward")
            deck_rt[i] = (now, True); ctx.inc("deck_onward"); return True
    if kc is not None and not NAV.grid[kc] and cp_ in NAV.cps:
        G = nav3d.pg; fy = b["y"] - nav3d_mod.FOOT_UP
        if G.nearest(b["x"], fy, b["z"], 1.0, 1.2) is not None:
            wl0_ = NAV.wlink; w_ = NAV.waypoint(cp_, b["x"], b["z"]); NAV.wlink = wl0_   # (the link note of the caller's own waypoint call is kept)
            ok = w_ is not None and math.hypot(w_[0] - b["x"], w_[1] - b["z"]) > 1.5 and G.nearest(w_[0], fy, w_[1], 1.0, DECK_ROUTE_DY) is not None
            if ok and in3_:   # v59z100
                ok = kc in dk_ and NAV._k(w_[0], w_[1]) in dk_
                if ok:
                    nav3d.leave(i, now, "deckroute"); ctx.inc("deck_route_from_n3d")
                    if ctx.rn("deck_route_from_n3d") <= 20: ctx.log(f"DECKROUTE bot{i} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) toward {cp_}: on a deck of the walking map, nav3d would plan the nearest exit -> nav3d lets go, the 2D route goes on")
    deck_rt[i] = (now, ok); ctx.inc("deck_route_2d" if ok else "deck_route_no")
    if ok and ctx.stats["deck_route_2d"] <= 12: ctx.log(f"DECKROUTE bot{i} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) agl {b['y'] - b['terr']:.1f} toward {cp_}: the deck goes on along the 2D route -> no nav3d exit")
    return ok

def _deck_entries(G, s0):
    e_ = deck_ent.get(s0)
    if e_ is None:
        comp = G.component(s0); e_ = (len(comp), [k for k in comp if G.flags[k] & 2])
        for k in comp: deck_ent[k] = e_
    return e_

def _deck_est(tg, cpn):
    """v59z90 rule (b) -> f(entry point) = estimated walk from the entry to the target (or, with no target, to control point cpn)"""
    if tg is None:
        return (lambda q: (NAV.dist(cpn, q[0], q[2]) or 0.0)) if cpn in NAV.cps else (lambda q: 0.0)
    td_ = [(n_, NAV.dist(n_, tg[0], tg[1])) for n_ in NAV.cps]; td_ = [(n_, d_) for n_, d_ in td_ if d_ is not None]
    def f(q):
        e_ = math.hypot(tg[0] - q[0], tg[1] - q[2])
        for n_, d_ in td_:
            de_ = NAV.dist(n_, q[0], q[2])
            if de_ is not None and abs(de_ - d_) > e_: e_ = abs(de_ - d_)
        return e_
    return f

def deck_guard(i, b, now):
    """-> True when the deck guard drives the bot this tick"""
    if not NAV3D or nav3d.pg is None or NAV is None or b.get("terr") is None or b.get("y") is None: return False
    if b.get("seated") == 1 or b.get("veh") not in (None, "0x00000000", "0"): return False   # drivers / passengers (a tank on the bridge)
    pl = ctx.plan.get(i); st = deck_st.get(i)
    if pl and pl.get("uw"): return False   # s8t474 UNDERWAY: walking a passage under a deck
    # v59z167 (USER 2026-11-22 17:00 test. FACTS [V log]: bot40 at base point _9_7 -> 'BOARD ... Lcvp ... passenger, 79 m' -> 'DECK bot40 BOARD on a deck
    # at (906.0,20.5,1538.9) ... -> entry (901.8,8.7,1555.5)' - the quay wall (Berlin_waterwall_M1) as a deck whose exits include the SEA FLOOR at its
    # foot (water 16.0), 22 m from the craft; then 'PRE no start node' in the water, STILL 20 s, 'decktimeout' after 60 s, 'not entered after 5 tries';
    # bots 28 / 25 / 32 / 16 / 36 the same, 69-79 s each): a walk into a landing craft at the shore (crew._shore_path goes off the quay into the water
    # by design) and a swimmer are not deck walks; exits under the water are no exits
    if pl is not None and (pl.get("shore_craft") or (NAV.water is not None and NAV.swimming(b["x"], b["z"], b.get("y")))):
        if st is not None: deck_st.pop(i, None); nav3d.leave(i, now, "deckshore"); ctx.inc("deck_skip_shore")
        return False
    if pl is None or pl.get("state") in ("OBJ", "OBJHOLD") or pl.get("bld") or pl.get("climb"):
        if st is not None: deck_st.pop(i, None); nav3d.leave(i, now, "deckplan")
        return False
    team = hits.team.get(i); G = nav3d.pg; fy = b["y"] - nav3d_mod.FOOT_UP; agl = b["y"] - b["terr"]
    if st is not None and (st["sol"] != b.get("sol") or now - st["t0"] > DECK_MAX_S):
        why_ = "respawn" if st["sol"] != b.get("sol") else "timeout"; deck_st.pop(i, None); nav3d.leave(i, now, "deck" + why_); deck_cool[i] = now + DECK_COOL_S
        ctx.inc("deck_" + why_); ctx.log(f"DECK bot{i} {why_} after {now - st['t0']:.0f} s at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f})"); return False
    if st is None:
        if team not in (1, 2) or agl < DECK_AGL or now < deck_cool.get(i, 0.0): return False
        kc = NAV._k(b["x"], b["z"])
        if kc is None or NAV.grid[kc]: return False
        if kc in (getattr(NAV, "deck_dry", None) or ()) and abs(fy - NAV.deck.get(kc, -1e9)) < 1.5: ctx.inc("deck_skip_drydeck"); return False   # s8t472 DRYDECK: a bridge the walking map knows - its 2D route is right (bot49 shuttled between this guard's entry and the gorge route)
        s0 = G.nearest(b["x"], fy, b["z"], 1.0, 1.2)
        if s0 is None: return False
        tg = _deck_target(pl)
        if tg is None and pl.get("state") in DECK_STAY:   # v59z90 (b): shoots / waits where it stands
            deck_cool[i] = now + DECK_STAY_S; ctx.inc("deck_stay_notarget"); return False
        if tg is not None and G.nearest(tg[0], fy, tg[1], 1.0, DECK_ROUTE_DY) is not None:   # v59z90 (b): its target lies on this deck level
            deck_cool[i] = now + DECK_STAY_S; ctx.inc("deck_stay_ontarget"); return False
        ncomp, ent = _deck_entries(G, s0)
        wl_ = getattr(NAV, "wl", None)
        if wl_ is not None and ent:   # v59z167: an exit under the water (a quay's sea floor) is no exit - the man floats at the surface [V bot40 entry y 8.7, water 16.0]
            n0_ = len(ent); ent = [k for k in ent if G.p(k)[1] >= wl_ - DECK_WET_EXIT_M]
            if len(ent) < n0_: ctx.inc("deck_exit_underwater_dropped")
        if not ent: deck_cool[i] = now + DECK_COOL_S; ctx.inc("deck_noentry"); return False
        cpn_ = None if tg is not None else (ctx.__dict__.get("last_obj") or {}).get(i)
        est_ = _deck_est(tg, cpn_)
        def sc(k): q = G.p(k); return math.hypot(q[0] - b["x"], q[2] - b["z"]) + est_(q)
        ek = min(ent, key=sc); q = G.p(ek)
        st = deck_st[i] = dict(sol=b.get("sol"), t0=now, goal=(q[0], q[1], q[2]), pl={"state": "DECK", "t0": now}); ctx.inc("deck_start")
        ctx.log(f"DECK bot{i} {pl.get('state')} on a deck at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) agl {agl:.1f}, piece {ncomp} nodes, "
                f"{len(ent)} entries -> entry ({q[0]:.1f},{q[1]:.1f},{q[2]:.1f}) {math.hypot(q[0] - b['x'], q[2] - b['z']):.0f} m + est. {est_(q):.0f} m walk"
                + (f" toward ({tg[0]:.0f},{tg[1]:.0f})" if tg else f" toward its objective {cpn_}"))
    kc = NAV._k(b["x"], b["z"])
    if agl < nav3d_mod.EXIT_AGL + 0.5 and kc is not None and not NAV.grid[kc]: r_ = "DONE"
    else: r_ = nav3d.step(i, b, st["pl"], now, team, st["goal"])
    if r_ is None:   # v59z223: no node to start from / no route: not for DECK_MAX_S on the spot
        s3_ = nav3d.st.get(i) or {}
        if now - max(s3_.get("nostart_t", -1e9), s3_.get("noplan_t", -1e9)) < 0.5:
            if now - st.setdefault("no_t", now) > DECK_NO_S:
                deck_st.pop(i, None); nav3d.leave(i, now, "decknoroute"); deck_cool[i] = now + DECK_COOL_S; mv_stop(i); ctx.inc("deck_noroute"); return False
        else: st.pop("no_t", None)
    else: st.pop("no_t", None)
    if r_ in ("DONE", "GROUND"):
        deck_st.pop(i, None); nav3d.leave(i, now, "deck"); deck_cool[i] = now + 3.0; mv_stop(i); ctx.inc("deck_done")
        _wi509.fresh(pl, gunuse.walk.get(i) if gunuse is not None else None); ctx.inc("deck_fresh")   # s8t509 FRESHDECK (rule in brainlib/wayin.py)
        ctx.log(f"DECK bot{i} off the deck at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) after {now - st['t0']:.1f} s"); return False
    if r_: st["pl"]["target"] = r_; mover.step(i, b, st["pl"], now)
    else: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)
    return True

def climb_step(i, b, now):
    c = climb[i]; x0, z0, x1, z1 = CLIMB_SEGS[c["s"]]
    if b.get("sol") != c["sol"] or (health.hp.get(i) or (1, 1))[0] <= 0: return _climb_end(i, b, c, "died", now)
    if b.get("seated") == 1 or b.get("veh") not in (None, "0x00000000", "0"): return _climb_end(i, b, c, "died (seated)", now)
    if c["phase"] == "walk":
        if now - c["t0"] > CLIMB_WALK_MAX_S: return _climb_end(i, b, c, "walk timeout", now)
        pl = ctx.plan.get(i)
        if not pl or not pl.get("climb"): pl = ctx.plan[i] = dict(state="MOVE", target=(x0, z0), t0=now, why=f"CLIMB test walk seg {c['s']}", climb=True)
        r_ = engineer.walk(i, b, pl, (x0, z0), now)
        if r_ == "nopath": return _climb_end(i, b, c, "walk nopath", now)
        if r_ != "arrived": return
        mv_stop(i); c.update(phase="climb", t1=now, prog=[now, b["x"], b["z"]], y0=b.get("y"), ymax=b.get("y"), last=[now, b["x"], b["z"]],
                             leg=1 if c["s"] in CLIMB_RT else None)
        ctx.inc("climb_started"); ctx.log(f"CLIMB start bot{i} seg {c['s']} at ({b['x']:.1f},{b.get('y', 0):.1f},{b['z']:.1f}) after a {now - c['t0']:.0f} s walk")
    if c.get("leg") == 2: x1, z1 = x0, z0   # v59v round trip: leg 2 drives back to the segment start
    d = math.hypot(x1 - b["x"], z1 - b["z"])
    if b.get("y") is not None: c["ymax"] = max(c["ymax"] if c["ymax"] is not None else b["y"], b["y"])
    if d < CLIMB_ARRIVE_M: return _climb_end(i, b, c, "reached", now)
    if now - c["t1"] > CLIMB_MAX_S: return _climb_end(i, b, c, "timeout", now)
    pr = c["prog"]
    if math.hypot(b["x"] - pr[1], b["z"] - pr[2]) >= CLIMB_STALL_M: c["prog"] = [now, b["x"], b["z"]]
    elif now - pr[0] > CLIMB_STALL_S: return _climb_end(i, b, c, "stalled", now)
    if now - c["last"][0] >= 1.0:
        lt = c["last"]; v_ = math.hypot(b["x"] - lt[1], b["z"] - lt[2]) / (now - lt[0]); c["last"] = [now, b["x"], b["z"]]
        ctx.log(f"CLIMB bot{i} seg {c['s']}{'' if not c.get('leg') else ' leg ' + str(c['leg'])} t {now - c['t1']:.1f} pos ({b['x']:.1f},{b.get('y', 0):.1f},{b['z']:.1f}) left {d:.1f} m v {v_:.2f} m/s hd {b.get('hd', 0):.0f} pose {b.get('pose')}")
    err = wrap(math.degrees(math.atan2(x1 - b["x"], z1 - b["z"])) - b.get("hd", 0.0))
    ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); ctx.send(f"mv {i} {x1:.2f} {z1:.2f} 1 400"); mover._wake(i, b)

# v59z90 OFF THE WALKING MAP (USER Market Garden test s8t161 screenshot: 'most of the axis troops sat like this in their spawn for the entire
# match'; FACTS at tools/buildnav3.py: two co-op spawn points lay 20-26 m outside the walking-map box, 2065 failed objective picks, the bots
# stood there with no plan). The box now holds every spawn point (buildnav3 box_ver 2, MAPGEN 10). Safety net for any bot that still ends up
# outside the box on dry ground (a vehicle left out there, a map built by hand): with no objective it walks straight to the nearest open
# land cell inside the box [D]; not on a deck / ship (more than OFFMAP_AGL_M above the terrain) and not with its terrain under water.
# s8t455 OFFMAPWET (FACT [V bf42brain.log 01:53:34-01:58:08]: bot24 stepped off a grounded Lcvp at (723,1296), 0.8 m of water, 54 m outside the walking map, and stood there 4.5 min
# 'plan None'): a man in water he can stand in walks back too (switch offmapwet)
OFFMAPWET_ON = _sw.flag("offmapwet", True); OFFMAP_WADE_M = 1.6
OFFMAP_AGL_M = 2.5
offmap_t = {}; offmap_w = {}
from brainlib import offmap as _offmap
def _offmap_walk(i, b, now):
    if NAV is None or b.get("terr") is None or b.get("y") is None or NAV._k(b["x"], b["z"]) is not None: return False
    if b["y"] - b["terr"] > OFFMAP_AGL_M or (NAV.wl is not None and b["terr"] < NAV.wl and not (OFFMAPWET_ON and NAV.wl - b["terr"] <= OFFMAP_WADE_M)): return False   # s8t455 OFFMAPWET
    c_ = offmap_t.get(i)
    if c_ is None or c_[0] != b.get("sol") or now - c_[1] > 10.0:
        land = NAV.box_entry(b["x"], b["z"]); c_ = offmap_t[i] = (b.get("sol"), now, land)
        ctx.inc("offmap_walk_start" if land else "offmap_walk_noland")
        if ctx.stats.get("offmap_walk_start", 0) + ctx.stats.get("offmap_walk_noland", 0) <= 30:
            ctx.log(f"OFFMAP bot{i} t{hits.team.get(i)} at ({b['x']:.1f},{b['z']:.1f}) outside the walking map -> " + (f"straight to ({land[0]:.1f},{land[1]:.1f}), {math.hypot(land[0] - b['x'], land[1] - b['z']):.0f} m" if land else "no land cell found"))
    land = c_[2]
    if not land: return False
    x_, z_, jp_ = _offmap.way(offmap_w.setdefault(i, {}), b.get("sol"), b["x"], b["z"], land, now)   # s8t498 OFFMAPROUND
    if jp_: ctx.inc("offmap_round"); ctx.send(f"jump {i} 150")
    err = wrap(math.degrees(math.atan2(x_ - b["x"], z_ - b["z"])) - b.get("hd", 0.0))
    ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); ctx.send(f"mv {i} {x_:.2f} {z_:.2f} 1 400"); mover._wake(i, b); ctx.inc("offmap_walk_ticks")
    return True

# v59z91 UNDER A DECK (s8t162: bots on the banks under the Arnhem bridge ramps and in the river under the deck followed the 2D route - which
# there means the deck 11-25 m above them - into the water and against the abutments). The map now walls the deck's sides (deck_rim.json) and
# swim exits no longer land under a deck; a bot that is under one all the same (fell off, old position) walks straight out to the nearest
# open land cell that is not a deck cell [D].
# v59z95 (FACT [V s8t163 log]: bot14 came under the iron bridge's south ramp through building link 9 at 23:34:45 and was still there at
# 23:36:58 - at (1186.8,1205.2) / (1189.3,1205.2) 'STUCK moved 0.00 m', JUMPPROBE hits at 0.42 m, 'wall toward the target' - its plans in that
# time were WIN (20 s still), VHUNT (29 s), OBJHOLD: all steer by the 2D cells there, which mean the deck 7 m above, and this walk ran only
# from the objective code (3 starts in 133 s)): (1) the main loop gives a man under a deck this walk before any other travel plan
# (UD_KEEP states and link / ladder / air travel excepted, and not while he sees an enemy); (2) an exit he was driven toward for
# UD_STALL_S without moving UD_STALL_M is excluded and the next nearest land is taken [D]
UD_KEEP = ("FIGHT", "UNDERFIRE", "BOARD", "STEAL", "REPAIR", "DISARM", "BREACH")   # v59z198: + BREACH
# s8t457 part 2 PIEROUT (USER 2026-12-17 19:26 round: 'Bots are still getting stuck under the pier, unable to navigate around the structures/unable to get above the pier/onto the pier
# once they fall below it'). FACTS [V replay_20261217-192643 (scratchpad t458/pier.py), bf42brain logs, the building map, SoldierSpawns.con]: 40 stays of 8 s+ under the Tarawa pier
# deck in one round, 2009 s in all, up to 183 s; the pier's under-deck space is split by cross-bracing rows no body passes (building-map nodes 'tight' at z ~1015 / 1023 / 1059 / 1067
# / 1103 / 1111); the Japanese 'pier2' spawn point lies UNDER the deck at (1404.0,60.8,1084.2) beside an HMG; 'SWIM bot61 ... exit (1402.0,1122.0) climbs out at (1403.5,1125.8) (4.7 m
# on the building map)' - a swim exit's climb-out point under the deck (surface 63.8); 'UNDERDECK bot39 t1 at (1404.0,61.8,1084.2) ... straight out to (1409.5,1133.5), 50 m' - the
# nearest dry land is the islet past the pier head, 50 m along under the deck through the bracing, while open water lies 5 m to the side. RULES [D] (switch pierout): a swim exit's
# climb-out node is never one under a deck; a man under a deck whose nearest land is more than UD_SIDE_M away (and no building-map way out was found) leaves sideways - to the
# nearest cell within UD_SIDE_M that is neither deck nor rim (water he can stand in counts). 0 = as before
PIEROUT_ON = _sw.flag("pierout", True); UD_SIDE_M = 10.0   # [D]
UD_STALL_S, UD_STALL_M = 8.0, 2.0
underdeck_t = {}; underdeck_bad = {}
# s8t454 UDWAY (USER 2026-12-17 FH Tarawa pic 4: 'bots remain getting stuck beneath the pier, halting their advance'). FACTS [V bf42brain.log + betio_pier_m1]: the straight
# line 'out' ran into the braces of the pile rows (every 7.3 m; the only gap in the row at z 1118 is x 1403-1404.5, men stood at x 1402.8 / 1404.8 / 1405.7 up to 50 s) - the 2D
# map knows nothing of what stands under a deck, the building map does (nav3d.pg). RULE [D] (switch udway): the way out is its cheapest path to a ground node
# with open 2D ground that is no deck / deck tail / deck rim cell; shared by men on the same metre for UDWAY_KEEP_S; none = the straight line as before
UDWAY_KEEP_S, UDWAY_EXP = 60.0, 9000   # [D]
ud_ways = {}
class _UdExits:
    def __contains__(self, k):
        x, _, z = nav3d.pg.p(k); c = NAV._k(x, z)
        return c is not None and not NAV.grid[c] and c not in NAV.deck and c not in NAV.deck_tail and c not in NAV.deck_rim
def _underdeck_way(b, now):
    """s8t454 UDWAY -> [(x, z)] from under the deck to open ground by the building map, or None"""
    pg = getattr(nav3d, "pg", None) if nav3d is not None else None
    if not _sw.flag("udway", True) or pg is None: return None
    key = (round(b["x"]), round(b["z"]), round(b["y"])); h = ud_ways.get(key)
    if h is not None and now - h[0] < UDWAY_KEEP_S: return h[1]
    s = pg.nearest(b["x"], b["y"] - 1.0, b["z"], rxz=1.0, ry=1.0); p = pg.to_exit(s, max_exp=UDWAY_EXP, exits=_UdExits()) if s is not None else None
    w = [(q[0], q[2]) for q in (pg.p(k) for k in pg.simplify(p))] if p else None
    if len(ud_ways) > 400: ud_ways.clear()
    ud_ways[key] = (now, w); ctx.inc("udway" if w else "udway_none"); return w
# s8t498 UDROOF. FACT [V BF1918 Broodseinde, two server rounds 12-22; scratch roofchk.py]: 'UNDERDECK bot47 at (962.1,75.3,962.0) under a deck (surface 0.0) -> straight out to (964.0,962.8)' - in a trench. The top of a trench wall
# is 2.0-2.1 m over its floor and within 1.25 m of the man: taken for a deck's overhang. 30 of 30 logged cases had NO floor over the man (Tarawa's pier: 19 of 25 had); the rule steered 58,807 / 42,301 bot ticks of the two rounds
# (350 / 287 walks, 191 / 140 of them stalled at the wall), at the places where most men were stuck.
# RULE [D] (switch udroof): a man / a cover spot is under a deck's overhang only when the floor lies over him (UDROOF_R). Swim exits and the way out keep the wide search. 0 = as before
UDROOF_ON, UDROOF_R = _sw.flag("udroof", True), 0.3
_UDC = {}
def _ud_near(x, z):
    """a deck cell or a cell of its rim within 2 cells of (x, z). s8t506: 25 look-ups for every man in every loop were 3 % of the brain's work [V SAMPLEPROF Kharkov]; the answer of a cell is kept until the decks change"""
    rim = getattr(NAV, "deck_rim", None) or set(); key = (id(NAV.deck), len(NAV.deck), len(rim))
    if _UDC.get("key") != key: _UDC.clear(); _UDC["key"] = key
    k0 = NAV._k(x, z); r = _UDC.get(k0) if k0 is not None else None
    if r is None:
        r = any((lambda k_: k_ is not None and (k_ in NAV.deck or k_ in rim))(NAV._k(x + dx, z + dz)) for dx in (-2, -1, 0, 1, 2) for dz in (-2, -1, 0, 1, 2))
        if k0 is not None: _UDC[k0] = r
    return r
def _ud_roof(x, z, y, r=1.25):
    """s8t458 PIEROUT: a building-map floor 2-8 m over a man at (x, z) (his body y; None = the water level) within 1.25 m, beside a deck - he would still be under the deck"""
    G = getattr(nav3d, "pg", None) if nav3d is not None else None
    if G is None or NAV is None or not getattr(NAV, "deck", None): return False
    if not _ud_near(x, z): return False   # a deck's floor, not a building's upper floor
    return _ud_roof_bld(G, x, z, y, r)
def _ud_roof_bld(G, x, z, y, r=1.25):
    y0 = (y - 1.0) if y is not None else (getattr(NAV, "wl", None) or 0.0)
    gi, gj = round(x / G.g), round(z / G.g); rr = int(math.ceil(r / G.g)) if r > 1.0 else int(r / G.g)   # (the Tarawa pier's top has gaps over its pile frames)
    for di in range(-rr, rr + 1):
        for dj in range(-rr, rr + 1):
            for q in G.cell.get((gi + di, gj + dj), ()):
                if y0 + 2.0 <= G.xyz[3 * q + 1] < y0 + 8.0: return True
    return False
# s8t459 UDSPOT (switch udspot; FACT [V bf42brain.log 21:46:35]: 'bot60 WIN to window spot 32637 (1406.5,60.5,1119.5) crouch' - a fight spot of spots.bin in the water
# UNDER the Betio pier deck, the man walked deeper under it): cover / window spots under a deck (NAV.under_deck, or a floor over them beside a deck: _ud_roof) are
# never chosen (spots.bad) - checked once per loaded spots file, only near deck / rim / tail cells
UDSPOT_ON = _sw.flag("udspot", True)
def _udspot_mark(sp):
    if not (UDSPOT_ON and PIEROUT_ON) or sp is None or NAV is None or not getattr(NAV, "deck", None): return 0
    try:
        blk_ = set()
        for k_ in list(NAV.deck) + list(getattr(NAV, "deck_rim", ()) or ()) + list(getattr(NAV, "deck_tail", ()) or ()):
            bx_, bz_ = (k_ % NAV.w) >> 2, (k_ // NAV.w) >> 2; blk_.update((bx_ + a_, bz_ + c_) for a_ in (-1, 0, 1) for c_ in (-1, 0, 1))
        n_ = 0
        for k in range(sp.n):
            x, y, z = sp.p(k); k2_ = NAV._k(x, z)
            if k2_ is None or ((k2_ % NAV.w) >> 2, (k2_ // NAV.w) >> 2) not in blk_: continue
            if NAV.under_deck(x, z, y + 1.0) or _ud_roof(x, z, y + 1.0, UDROOF_R if UDROOF_ON else 1.25): sp.bad.add(k); n_ += 1
        ctx.inc("udspot_bad", n_); ctx.log(f"UDSPOT {n_} cover / window spots under a deck left out")
        return n_
    except Exception as e_: ctx.log(f"UDSPOT failed {e_!r}"); return 0
_udspot_mark(holds.spots if "holds" in globals() else None)
def _udswim_mark():
    """s8t459 UDSWIM (rule at nav.UDSWIM_ON): the cells a swim way may not cross nor end in - under a building-map floor 2-8 m over the water within 2 cells
    of a deck / rim / tail cell (_ud_roof_bld; water, and the dry ground under a pier: offline check, a swimmer west of the Tarawa pier was sent to
    land at (1408,1076) under its deck), and deck / tail cells UDSWIM_LOW_M or less over the water -> NAV.ud_swim"""
    if not (getattr(navmod, "UDSWIM_ON", False) and PIEROUT_ON) or NAV is None or not getattr(NAV, "deck", None) or getattr(NAV, "water", None) is None or NAV.wl is None: return 0
    G = getattr(nav3d, "pg", None) if nav3d is not None else None
    try:
        t0_ = time.time(); out = set(); seen = set(); w_, h_ = NAV.w, NAV.h
        for k_, y_ in NAV.deck.items():
            if y_ is not None and y_ - NAV.wl <= navmod.UDSWIM_LOW_M: out.add(k_)
        for k_ in NAV.deck_tail:
            y_ = NAV.deck.get(k_)
            if y_ is None or y_ - NAV.wl <= navmod.UDSWIM_LOW_M: out.add(k_)
        if G is not None:
            for k_ in list(NAV.deck) + list(getattr(NAV, "deck_rim", ()) or ()) + list(NAV.deck_tail):
                cx_, cz_ = k_ % w_, k_ // w_
                for a_ in range(-2, 3):
                    for c_ in range(-2, 3):
                        if not (0 <= cx_ + a_ < w_ and 0 <= cz_ + c_ < h_): continue
                        q_ = (cz_ + c_) * w_ + cx_ + a_
                        if q_ in seen: continue
                        seen.add(q_)
                        if q_ in out or NAV.grid[q_]: continue
                        if _ud_roof_bld(G, NAV.x0 + q_ % w_ + 0.5, NAV.z0 + q_ // w_ + 0.5, NAV.wl): out.add(q_)   # a swimmer's body y ~ the water level (as UNDERDECK passes it)
        NAV.ud_swim = out; ctx.inc("udswim_cells", len(out))
        ctx.log(f"UDSWIM {len(out)} cells under a deck shut for swim ways ({len(seen)} cells beside decks looked at, {time.time() - t0_:.1f} s)")
        return len(out)
    except Exception as e_: ctx.log(f"UDSWIM failed {e_!r}"); return 0
_udswim_mark()
# s8t460 PIERCAP (USER 2026-12-18: 'Study my cap of the pier with the LVT4 ... I drove up to the point, everyone got out, I hid under the pier whilst I capped
# the pier'; facts / rules in brainlib/piercap.py; switch piercap): capture spots under a raised deck that carries a point; men below the deck within its
# radius hold there until the point is theirs (main loop hook before the swim logic); crew.py parks the APC beside the deck and puts everyone out
PIERCAP_ON = _sw.flag("piercap", True); piercap = None
if PIERCAP_ON and NAV is not None and NAV3D:
    try:
        from brainlib.piercap import PierCap
        _pc_y = {}
        try:
            _pc_vm = json.load(open(os.path.join(HERE, "Maps", LEVEL, "vehicles.json"))).get("cps") or {}
            for n_, c_ in (NAV.cps or {}).items():
                m_ = min(_pc_vm.items(), key=lambda q_: math.hypot(q_[1][0] - c_[0], q_[1][2] - c_[1]), default=None)
                if m_ is not None and math.hypot(m_[1][0] - c_[0], m_[1][2] - c_[1]) <= 5.0: _pc_y[n_] = float(m_[1][1])
        except (OSError, ValueError, KeyError, TypeError, IndexError): pass
        piercap = PierCap(ctx, NAV, nav3d, cps, lambda i_: hits.team.get(i_), CAPTURABLE, CP_ONLY, mover, fighter, perc,
                          lambda i_: release(i_), lambda i_: mv_stop(i_), CTL_MS, ypos=_pc_y)
        if not piercap.pts: piercap = None   # no point on a raised deck: nothing to do on this map
        crew.piercap = piercap
    except Exception as e_: piercap = None; ctx.log(f"PIERCAP failed {e_!r}")
UD_KEEP = UD_KEEP + ("CAPHOLD",)
def _ud_side(b, bad=(), rmax=None):
    """s8t457 PIEROUT -> (x, z) 1 m past the nearest cell within UD_SIDE_M (16 bearings) that is neither a deck nor a rim cell, with no deck floor over it (s8t458) - water a man stands
    in first, deep water (he swims on from there - swim exits never end under a deck) when there is nothing else; or None"""
    dk = NAV.deck; rim = getattr(NAV, "deck_rim", None) or set(); best = None; deep = None
    sd_ = getattr(NAV, "deck_side", None) or (); tl_ = getattr(NAV, "tail_y", None) or ()   # s8t492 UNDERSIDE (rules at navmod.UNDERSIDE_ON)
    hf_ = _gun_hfn() if tl_ else None; feet_ = b["y"] - 1.0 if b.get("y") is not None else None
    for a in range(0, 360, 22):
        sa, ca = math.sin(math.radians(a)), math.cos(math.radians(a)); d = 1.0; low_ = NAV._k(b["x"], b["z"]) in tl_
        while d <= (UD_SIDE_M if rmax is None else rmax):
            x, z = b["x"] + sa * d, b["z"] + ca * d; k = NAV._k(x, z)
            if k is None: break
            if getattr(navmod, "DECKEND_ON", False) and NAV.grid[k] and k not in rim and k not in sd_: break   # s8t473 DECKEND (rule at navmod.DECKEND_ON): a cell the walking map blocks (a bank) ends the ray - no exit there
            if k in tl_: low_ = True
            elif low_ and k not in dk and k not in rim and k not in sd_ and (hf_ is None or feet_ is None or hf_(x, z) > feet_ + navmod.UNDER_STEP_M): break   # s8t492: past the deck's low end lies the bank top, over his head - no way out for a man below [V offline: 227 of 4807 floor points under the Alpenfestung bridge]
            if k not in dk and k not in rim and k not in sd_ and k not in tl_ and not _ud_roof(x, z, b.get("y")):   # s8t458: and no deck floor over it (the walking map's deck cells are narrower than the deck)
                p = (round(x + sa, 1), round(z + ca, 1))
                if p not in bad:
                    if not NAV.in_water(x, z):
                        if best is None or d < best[0]: best = (d, p)
                    elif deep is None or d < deep[0]: deep = (d, p)
                break
            d += 1.0
    return best[1] if best is not None else (deep[1] if deep is not None else None)
def _ud_dry(x, z):
    """under a bridge over a dry drop: one of its deck cells (s8t472 deck_dry), or (s8t492 UNDERSIDE) a rim / side / tail cell within 4 cells of one"""
    k = NAV._k(x, z); dry = getattr(NAV, "deck_dry", None) or ()
    if k is None or not dry: return False
    if k in dry: return True
    if not getattr(navmod, "UNDERSIDE_ON", False) or not (k in (getattr(NAV, "tail_y", None) or ()) or k in (getattr(NAV, "deck_side", None) or ()) or k in (getattr(NAV, "deck_rim", None) or ())): return False
    return any(k + dz * NAV.w + dx in dry for dz in range(-4, 5) for dx in range(-4, 5))
def _underdeck_walk(i, b, now):
    if NAV is None or not getattr(NAV, "deck", None) or b.get("y") is None: return False
    if (ctx.plan.get(i) or {}).get("uw"): return False   # s8t474 UNDERWAY: on his way through a passage under the deck
    if not NAV.under_deck(b["x"], b["z"], b["y"]) and not (PIEROUT_ON and _ud_roof(b["x"], b["z"], b["y"], UDROOF_R if UDROOF_ON else 1.25)): return False   # s8t498 UDROOF; s8t458: or under the deck's overhang (cells the walking map has as water)
    dry_ = _ud_dry(b["x"], b["z"])   # s8t472 DRYDECK (rule at navmod.DRYDECK_ON): under a bridge over a dry drop
    if (getattr(NAV, "water", None) is None and not dry_) or (getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b["y"])): return False   # in the water: the swim logic (its exits skip deck cells)
    c_ = underdeck_t.get(i)
    if c_ is not None and c_[0] != b.get("sol"): c_ = None; underdeck_bad.pop(i, None)
    if c_ is None or now - c_[1] > 10.0:
        bad = underdeck_bad.get(i) or []
        if c_ is not None and c_[2] and c_[5] - c_[1] >= UD_STALL_S and now - c_[5] < 2.0 and math.hypot(b["x"] - c_[3], b["z"] - c_[4]) < UD_STALL_M:
            bad = underdeck_bad[i] = (bad + [c_[2]])[-8:]; ctx.inc("underdeck_walk_stall")
        elif c_ is None or now - c_[5] > 30.0: underdeck_bad.pop(i, None); bad = []
        wa_ = getattr(navmod, "SWIMTRAP_ON", False) and not dry_ and NAV.near_water(b["x"], b["z"])   # s8t473 SWIMTRAP (rule at navmod.SWIMTRAP_ON): at the water's edge under a deck - the land the water leads to [V bot59: the bank top 8 m up]
        land = None if dry_ else NAV.nearest_land(b["x"], b["z"], exclude=bad, learned=wa_, far=wa_)   # s8t472 DRYDECK: on dry ground every cell is land - out sideways
        if PIEROUT_ON and (land is None or math.hypot(land[0] - b["x"], land[1] - b["z"]) > UD_SIDE_M):   # s8t457 PIEROUT (rule at PIEROUT_ON): out sideways
            sd_ = _ud_side(b, bad)
            if sd_ is None and dry_ and getattr(navmod, "UNDERSIDE_ON", False): sd_ = _ud_side(b, bad, rmax=2 * UD_SIDE_M); ctx.inc("underdeck_side_far" if sd_ is not None else "underdeck_side_none")   # s8t492: deep in a corner beside a foundation [V (1248,1120)]
            if sd_ is not None: land = sd_; ctx.inc("underdeck_side")
        c_ = underdeck_t[i] = [b.get("sol"), now, land, b["x"], b["z"], now]; ctx.inc("underdeck_walk_start" if land else "underdeck_walk_noland")
        if ctx.stats.get("underdeck_walk_start", 0) + ctx.stats.get("underdeck_walk_noland", 0) <= 30:
            ctx.log(f"UNDERDECK bot{i} t{hits.team.get(i)} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) under a deck (surface {NAV.deck.get(NAV._k(b['x'], b['z']), 0):.1f}) -> "
                    + (f"straight out to ({land[0]:.1f},{land[1]:.1f}), {math.hypot(land[0] - b['x'], land[1] - b['z']):.0f} m" if land else "no land cell found") + (f", {len(bad)} exits excluded" if bad else ""))
    land = c_[2]; c_[5] = now
    if len(c_) < 7:   # s8t454 UDWAY: found once per start of the walk
        try: w_ = _underdeck_way(b, now)
        except Exception as e_: w_ = None; ctx.inc("udway_exc"); (ctx.stats["udway_exc"] <= 3) and ctx.log(f"UDWAY failed {e_!r}")
        c_.append(list(w_[1:]) if w_ and len(w_) > 1 and w_[-1] not in (underdeck_bad.get(i) or []) else None)
        if c_[6] and PIEROUT_ON:   # s8t458 PIEROUT: the building map's way out ends at its zone's edge - under the deck's rim (a cell the walking map shuts); one step on beyond it
            o_ = _ud_side(dict(x=c_[6][-1][0], z=c_[6][-1][1]), rmax=4.0)
            if o_ is not None: c_[6].append(o_); ctx.inc("udway_step_out")
        if c_[6] and getattr(navmod, "SWIMTRAP_ON", False):   # s8t473 SWIMTRAP: a way out that ends at a bank the walking map shuts / on a deck's end is none [V bot59 UDWAY -> (1199.0,460.8), a blocked bank cell]
            ke_ = NAV._k(c_[6][-1][0], c_[6][-1][1])
            if ke_ is None or (NAV.grid[ke_] and ke_ not in (getattr(NAV, "deck_rim", None) or ()) and ke_ not in (getattr(NAV, "deck_side", None) or ())) or ke_ in NAV.deck_tail or NAV.deck_end_land(ke_): c_[6] = None; ctx.inc("udway_dead_end")
        if legsight.LIPBACK_ON:   # s8t493 LIPBACK (rules in legsight.py): back up the bank he came down, not on down into the gorge
            try: up_ = legsight.back_up(NAV, _gun_hfn(), b, c_[6][-1] if c_[6] else c_[2], underdeck_bad.get(i) or ())
            except Exception as e_: up_ = None; ctx.inc("lipback_exc"); (ctx.stats["lipback_exc"] <= 3) and ctx.log(f"LIPBACK failed {e_!r}")
            if up_ is not None:
                c_[6] = None; c_[2] = up_; ctx.inc("lipback")
                if ctx.rn("lipback") <= 40: ctx.log(f"LIPBACK bot{i} t{hits.team.get(i)} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): back up the bank to ({up_[0]:.1f},{up_[1]:.1f}), {math.hypot(up_[0] - b['x'], up_[1] - b['z']):.0f} m")
        land = c_[2]
        if c_[6]: c_[2] = c_[6][-1]; land = c_[2]; (ctx.rn("udway") <= 25) and ctx.log(f"UDWAY bot{i} at ({b['x']:.1f},{b['z']:.1f}): out from under the deck by {[(round(q[0], 1), round(q[1], 1)) for q in c_[6]][:6]}")
    if c_[6]:
        while len(c_[6]) > 1 and math.hypot(c_[6][0][0] - b["x"], c_[6][0][1] - b["z"]) < 0.7: c_[6].pop(0)
        land = c_[6][0]
    if not land: return False
    err = wrap(math.degrees(math.atan2(land[0] - b["x"], land[1] - b["z"])) - b.get("hd", 0.0))
    ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); ctx.send(f"mv {i} {land[0]:.2f} {land[1]:.2f} 1 400"); mover._wake(i, b); ctx.inc("underdeck_walk_ticks")
    return True

# s8t506 DECKGO. FACTS [V Broodseinde server round 03:28, counter deckedge_ticks (in no log line before the COUNTERS line)]: 10550 ticks of 'back onto the deck' in seven minutes, 13 men; at (960,990) four men turned on the spot for 346 s
# together (381 s in the round before): they stood on a trench's duck boards (feet 76.2) and their way led off them onto the trench's parapet, floor 76.0-76.4 on the building map - but the terrain below the parapet is the trench's slope
# (74-75), so the rule took them for men about to drop and fetched them back each time they reached the edge. RULES [D] (switch deckgo): (1) nobody is fetched back when the way to his next point (its first DG_LOOK_M metres) has a floor at his
# feet's height (building map or terrain, DG_DY_M); (2) after DG_TRIES fetches within DG_WIN_S at one place he is let go for DG_FREE_S - an order that never lasts helps nobody. 0 = as before
DECKGO_ON = _flag("deckgo", True)
DG_LOOK_M, DG_DY_M, DG_TRIES, DG_WIN_S, DG_FREE_S, DG_R = 3.0, 0.8, 4, 30.0, 15.0, 4.0
dg_ep = {}   # bot -> [x, z, fetches, first, last tick, free until]
def _deck_level_way(b, t):
    if not t or t == "GROUND" or b.get("y") is None: return False
    try: d = math.hypot(t[0] - b["x"], t[1] - b["z"]); fy = b["y"] - 1.0
    except (TypeError, IndexError): return False
    if d < 0.3 or d > 40.0: return False
    pg_ = nav3d.pg if NAV3D else None; n = max(1, int(min(d, DG_LOOK_M) / 0.5))
    for s in range(1, n + 1):
        x = b["x"] + (t[0] - b["x"]) * s * 0.5 / d; z = b["z"] + (t[1] - b["z"]) * s * 0.5 / d
        h_ = crew.vn.height(x, z) if crew.vn is not None else -1e9
        if h_ >= fy - DG_DY_M: continue   # the terrain itself
        if pg_ is None or pg_.nearest(x, fy, z, 0.6, DG_DY_M) is None: return False
    return True
def _deck_again(i, b, now):
    e = dg_ep.get(i)
    if e is None or now - e[3] > DG_WIN_S or math.hypot(e[0] - b["x"], e[1] - b["z"]) > DG_R:
        if e is not None and now < e[5] and math.hypot(e[0] - b["x"], e[1] - b["z"]) <= DG_R: return True
        dg_ep[i] = [b["x"], b["z"], 1, now, now, 0.0]; return False
    if now < e[5]: return True
    if now - e[4] > 0.7: e[2] += 1   # a new fetch, not the next tick of this one
    e[4] = now
    if e[2] > DG_TRIES: e[5] = now + DG_FREE_S; e[2] = 0; e[3] = now; return True
    return False
DE_STATES = ("OBJ", "MOVE", "HUNT", "VHUNT")   # s8t454 DECKEDGE (rules at nav.DECKTAIL_ON): plans that walk on
def _deckedge_step(i, b, now):
    """s8t454: a man at a deck's height on the rim cell beside it steps back onto the deck before he walks on"""
    q = NAV.deck_step(b["x"], b["z"], b.get("y"), b.get("terr")) if NAV is not None and getattr(NAV, "deck_rim", None) else None
    if q is None or (ctx.plan.get(i) or {}).get("uw"): return False   # s8t474 UNDERWAY: not on a passage walk under the deck
    if DECKGO_ON and _deck_level_way(b, (ctx.plan.get(i) or {}).get("target")): ctx.inc("deckedge_level_way"); return False   # s8t506 DECKGO
    if DECKGO_ON and _deck_again(i, b, now): ctx.inc("deckedge_let_go"); return False
    err = wrap(math.degrees(math.atan2(q[0] - b["x"], q[1] - b["z"])) - b.get("hd", 0.0))
    ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); ctx.send(f"mv {i} {q[0]:.2f} {q[1]:.2f} 1 400"); mover._wake(i, b); ctx.inc("deckedge_ticks")
    if ctx.rn("deckedge_ticks") <= 1 or now - deckedge_t.get(i, -1e9) > 10.0: ctx.log(f"DECKEDGE bot{i} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) beside a deck -> back onto it at ({q[0]:.1f},{q[1]:.1f})")
    deckedge_t[i] = now; return True
deckedge_t = {}
try: from brainlib.ferry import LCXLCT_ON   # s8t457
except Exception: LCXLCT_ON = False
def _lct_off(i, b, now):
    """s8t455 LCTWALK (rules at naval.LCTWALK_ON): a man on the deck of a landed tank landing craft with nothing to board there walks off over its bow"""
    nv = crew.naval
    if nv is None or not getattr(nv, "lctwalk", False): return False
    r = nv.craft_off(i, b, now, wait=True)
    if r is None or r[0] in ("fail", "use"): return False
    st_ = (ctx.plan.get(i) or {}).get("state")
    if CREW_ON and VEH_ON and (st_ in (None, "OBJ", "HOLD") or (LCXLCT_ON and st_ in DE_STATES)) and crew.want_board(i, b, ctx.plan.get(i), now, ab.controlled): ctx.inc("lctoff_board"); return True   # a tank stands there (again)
    if r[0] == "hold": ctx.send(f"ctl {i} 0.00 0.000 {CTL_MS}"); return True
    if r[0] == "climb": nv.climb_step(i, b, r[1]); mover._wake(i, b); return True
    q = r[1]; err = wrap(math.degrees(math.atan2(q[0] - b["x"], q[1] - b["z"])) - b.get("hd", 0.0))
    ctx.send(f"ctl {i} 0.00 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); ctx.send(f"mv {i} {q[0]:.2f} {q[1]:.2f} 1 400"); mover._wake(i, b); return True

# v59z207 BUNKER ROUTE SPREAD (USER 2026-11-29 Omaha test 13:56: 'Allied bots only seemed to go up one of the bunkers (left bunker) when attacking the
# inland points, despite the other bunker being the safer route'). FACTS [V replay_20261129-135637 (session scratchpad rep_beachx.py, rep_stairs.py),
# nav point fields (bunker_route.py)]: every walking route from the beach to commandpost / german_base runs through a building link - west bunker links
# 9 / 10 (entry (949,1135)), east bunker link 15 (entry (1072,1132)); the fields split the beach at x ~1035, and from the beach spawn (992,1038) the two
# cost nearly the same (commandpost 453 m west, ~470 m east). 93 % of the Allied soldier-seconds on the beach were west of x 1035, so 149 Allied lives
# entered the west bunker, 14 the east one (BLD log: links 9 / 10 only). Allied deaths per soldier-second on the beach band near the west bunker ran
# ~2x those near the east one (48 in 3575 s vs 4 in 589 s) - the user's 'safer'. [V code] every attacker descends the same deterministic field (or the
# team threat field, which prices exposure to KNOWN enemies only): nothing spread men over near-equal passages or looked at where the team was dying.
# RULES [D]: an attacker walking to a point compares, once per LR_REDO_S, the building passages that point's field routes through (links the field
# carries; entries within LR_GROUP_M form one passage): cost = its walk to the entry (coarse field) + the field from the entry. The route crosses a
# passage only when the cheapest one is within LR_THRU_M of its own field value. Passages costing more than LR_DETOUR_F x the cheapest + LR_DETOUR_M
# are out; score = cost + LR_LOAD_M per team-mate that chose the passage for that point in the last LR_LOAD_S + LR_DEATH_M per team soldier lost on
# foot within LR_DEATH_R of its entry in the last LR_DEATH_S + 0..LR_JITTER_M at random (the lanes' x (1 +- LANE_JITTER) on a ~500 m route swamped
# the passages' 40 m difference and a 100 m loss term offline: 7 of 10 picks east with 4 losses at the west entry). A passage other than the one its route takes -> the bot walks to that
# entry first (coarse path, like a flank via; LR_WALK_S + 0.6 s per m) and starts that link's building walk there (BLD_START_M).
LR_ON = _flag("bunkerspread", True)   # switch bunkerspread.txt '0' = off
# v59z210 (USER 2026-11-29 Omaha test 20:32: 'Allied bots still are ignoring the right bunker'). FACTS [V bf42brain.log 20:36-20:45, replay 203205]: with
# both doors open the beach bots' losses at the entries (west 10-12, east 3-8 within LR_DEATH_R in LR_DEATH_S, x LR_DEATH_M) sent 30 picks to link 29
# at (966,1218) on the bluff top - reached only by the left-flank gate, 25-28 % longer than the cheapest bunker passage, inside the old 1.3 x + 40 m
# cap: 36 lives left the beach through the gate, 4 through the west bunker, 0 through the east one. Detour cap 1.3 x + 40 m -> 1.15 x + 30 m [D]
# v59z218 GATES ARE PASSAGES (USER 2026-11-30 Omaha test 23:02: 'Bots were still heavily favoring the left flank as opposed to the right bunker flank').
# FACTS [V bf42brain.log, session scratchpad exits.py on the real map with the doors open and gate coil 86 blown]: the cost from the beach to commandpost
# by the gate, the west bunker and the east bunker is 464-485 / 464-486 / 463-520 m (east +7-25 %) - men landing west of x 985 all took the gate (the
# field's route crosses no building passage: the picker returned), and of the 61 picks made 33 were link 29 at (966,1218), reached only THROUGH the
# gate, with the gate's own losses never counted; the gate zone held 8-23 Allied men from 23:10 to the end. NOW a blown gate is a passage like a
# building's: cost = the walk to its entry + the field from there; a man in the queue (within LR_QUEUE_R) counts LR_QUEUE_M, deaths within LR_DEATH_R of
# it LR_DEATH_M (at most LR_DEATH_CAP deaths of any passage), and a building passage whose walk goes through a gate carries that gate's queue and deaths
# too. Detour cap 1.15 x + 30 m -> 1.35 x + 60 m (safe now: the losses that sent men to link 29 sit at the gate); a man within LR_KEEP_M of the gate he
# is walking to keeps his way
LR_GROUP_M, LR_THRU_M, LR_DETOUR_F, LR_DETOUR_M, LR_MAX_M = 35.0, 30.0, 1.35, 60.0, 300.0
LR_QUEUE_R, LR_QUEUE_M, LR_DEATH_CAP, LR_KEEP_M, LR_VIA_M = 14.0, 6.0, 8, 30.0, 6.0
LR_ON_CELLS = 150   # [D] v59z222: a passage's way on is followed this far for gates
LR_LOAD_M, LR_LOAD_S, LR_DEATH_M, LR_DEATH_R, LR_DEATH_S, LR_REDO_S, LR_WALK_S, LR_JITTER_M = 20.0, 60.0, 25.0, 30.0, 180.0, 30.0, 15.0, 30.0
lr_cache, lr_choice, lr_deaths = {}, [], {1: [], 2: []}   # cp -> (field, bad links, passages); (time, team, cp, passage, bot); team -> [(time, x, z)]

def _lr_groups(cp):
    """v59z207: the building passages point cp's field routes through -> [[key, entry x, entry z, [(link, entry cell, exit cell, field at the entry)]]]
    (cached per field object and number of bad links)"""
    f = NAV.field.get(cp)
    if f is None or not NAV.links: return []
    c_ = lr_cache.get(cp)
    if c_ is not None and c_[0] is f and c_[1] == len(NAV.link_bad): return c_[2]
    ent = []
    for li, L in enumerate(NAV.links):
        if li in NAV.link_bad: continue
        a, b_, c = L[0], L[1], L[2]; fa, fb = f[a], f[b_]
        if fa == 65535 or fb == 65535: continue
        s, e, fs, fe = (a, b_, fa, fb) if fa > fb else (b_, a, fb, fa)
        if abs(fs - (fe + c)) <= 2: ent.append((li, s, e, fs))   # the field's value at the entry came through this link
    groups = []
    for li, s, e, fs in sorted(ent, key=lambda q: q[3]):
        sx, sz = NAV.x0 + s % NAV.w + 0.5, NAV.z0 + s // NAV.w + 0.5
        for g_ in groups:
            if math.hypot(g_[1] - sx, g_[2] - sz) <= LR_GROUP_M: g_[3].append((li, s, e, fs)); break
        else: groups.append([len(groups), sx, sz, [(li, s, e, fs)]])
    lr_cache[cp] = (f, len(NAV.link_bad), groups); return groups

def _field_descend(f, x, z, n):
    """v59z218: the cell (k) n steps down field f from (x, z) (8 neighbours, no corner cutting); None without a field there"""
    k = NAV.open_k(x, z)
    if k is None or f[k] == 65535: return None
    w, h, g = NAV.w, NAV.h, NAV.grid
    for _ in range(n):
        gx, gz = k % w, k // w; best = None
        for ox in (-1, 0, 1):
            for oz in (-1, 0, 1):
                if not (ox or oz) or not (0 <= gx + ox < w and 0 <= gz + oz < h): continue
                m = (gz + oz) * w + gx + ox
                if f[m] >= f[k] or (ox and oz and (g[gz * w + gx + ox] or g[(gz + oz) * w + gx])): continue
                if best is None or f[m] < f[best]: best = m
        if best is None: break
        k = best
    return k

def _lr_gate_groups(cp):
    """v59z218: the blown gates as passages of point cp's field -> like _lr_groups' entries, link None: [[key, entry x, entry z, [(None, entry cell, exit
    cell, field at the entry)]]] - only a gate the field's route goes through (the way down from the higher side runs over the coil)"""
    out = []; f = NAV.field.get(cp)
    if f is None or breach is None: return out
    for gi, g, w in breach.gates_open():
        ks = [NAV.open_k(s_["spot"][0], s_["spot"][1], 2) for s_ in g["sides"]]
        if len(ks) != 2 or None in ks or f[ks[0]] == 65535 or f[ks[1]] == 65535: continue
        s, e = (ks[0], ks[1]) if f[ks[0]] > f[ks[1]] else (ks[1], ks[0]); k = s; thru = False
        for _ in range(16):
            k2 = _field_descend(f, NAV.x0 + k % NAV.w + 0.5, NAV.z0 + k // NAV.w + 0.5, 1)
            if k2 is None or k2 == k: break
            k = k2; lx_, lz_ = breach.gate_local(gi, NAV.x0 + k % NAV.w + 0.5, NAV.z0 + k // NAV.w + 0.5)
            if abs(lx_) < 1.0 and -6.0 < lz_ < 6.0: thru = True; break
        if thru: out.append([f"g{gi}", NAV.x0 + s % NAV.w + 0.5, NAV.z0 + s // NAV.w + 0.5, [(None, s, e, f[s])]])
    return out

lr_on_cache = {}   # (field id, exit cell) -> (field, number of open gates, gates its way on runs through)
def _lr_gates_on(f, e):
    """v59z222: the blown gates the field's way from exit cell e runs through within LR_ON_CELLS steps. FACT [V test_s312 on the map with the thin walls]: link 43 (822,1124)-(830,1123) joins
    two sides of a room in the west pillbox, both on the beach; its way on is the gate, but only the walk TO an entry was checked for gates: 9 of 30 men were sent to it, the gate's queue and
    losses never counted"""
    og = breach.gates_open(); c_ = lr_on_cache.get((id(f), e))
    if c_ is not None and c_[0] is f and c_[1] == len(og): return c_[2]
    out = set(); k = e
    for _ in range(LR_ON_CELLS):
        k2 = _field_descend(f, NAV.x0 + k % NAV.w + 0.5, NAV.z0 + k // NAV.w + 0.5, 1)
        if k2 is None or k2 == k: break
        k = k2
        for gi_, g_, w_ in og:
            if abs(NAV.x0 + k % NAV.w - g_["c"][0]) < LR_VIA_M and abs(NAV.z0 + k // NAV.w - g_["c"][1]) < LR_VIA_M: out.add(gi_)
    if len(lr_on_cache) > 400: lr_on_cache.clear()
    lr_on_cache[(id(f), e)] = (f, len(og), out); return out

def _gate_queue(gi, team, side_x, side_z):
    """v59z218: team's men on foot within LR_QUEUE_R of gate gi on the side of (side_x, side_z)"""
    sx, _ = breach.gate_local(gi, side_x, side_z); g = breach.gates[gi]; n = 0
    for j, bj in ctx.bots.items():
        if bj.get("kind") != 2 or bj.get("x") is None or bj.get("veh") not in (None, "0x00000000", "0") or hits.team.get(j) != team: continue
        if abs(bj["x"] - g["c"][0]) > LR_QUEUE_R or abs(bj["z"] - g["c"][1]) > LR_QUEUE_R: continue
        if breach.gate_local(gi, bj["x"], bj["z"])[0] * sx > 0: n += 1
    return n

def _lr_pick(i, b, pl, now):
    """v59z207: choose the passage for bot i's walk to pl['cp'] (rules at LR_ON) -> sets pl['lr'] (done = keep the route); None while a field is pending"""
    groups = _lr_groups(pl["cp"])
    try: groups = groups + _lr_gate_groups(pl["cp"])   # v59z218
    except Exception as e_: ctx.inc("lr_gate_exc")
    if len(groups) < 2: pl["lr"] = dict(done=True, t=now, fid=id(NAV.field.get(pl["cp"]))); return
    kb = NAV.open_k(b["x"], b["z"]); f = NAV.field[pl["cp"]]
    if kb is None or f[kb] == 65535: return
    NAV._build_coarse(); cn_ = NAV._cn[kb]
    if cn_ < 0: return
    best = []
    for gk, gx, gz, lst in groups:
        if math.hypot(gx - b["x"], gz - b["z"]) > LR_MAX_M: continue
        cb_ = None
        for li, s, e, fs in lst:
            if NAV._cn[s] < 0: continue
            cf = NAV.coarse_field(s)
            if cf is None: ctx.inc("lr_pending"); return   # decided on a later tick
            if cf[cn_] == 65535: continue
            tot = (cf[cn_] * lanes_mod.CF_SCALE + fs) / 10.0
            if cb_ is None or tot < cb_[0]: cb_ = (tot, li, s, cf, e)
        if cb_: best.append((cb_[0], gk, gx, gz, cb_[1], cb_[2], cb_[3], cb_[4]))
    if len(best) < 2: pl["lr"] = dict(done=True, t=now, fid=id(NAV.field.get(pl["cp"]))); return
    own = min(best, key=lambda q_: q_[0]); c0 = own[0]
    if c0 > f[kb] / 10.0 + LR_THRU_M: pl["lr"] = dict(done=True, t=now, fid=id(NAV.field.get(pl["cp"]))); return   # the route crosses no passage (a way on the walking map is shorter)
    team = hits.team.get(i); cand = []
    if isinstance(own[1], str) and math.hypot(own[2] - b["x"], own[3] - b["z"]) < LR_KEEP_M:   # v59z218: already at the gate it is walking to
        pl["lr"] = dict(done=True, t=now, fid=id(f)); ctx.inc("lr_gate_keep"); return
    if CLIMB_KEEP and not isinstance(own[1], str) and own[6][cn_] * lanes_mod.CF_SCALE / 10.0 < LR_KEEP_WALK_M and math.hypot(own[2] - b["x"], own[3] - b["z"]) < LR_KEEP_WALK_M:
        pl["lr"] = dict(done=True, t=now, fid=id(f)); ctx.inc("lr_link_keep"); return   # v59z220: at the bunker it is walking to (10 men 5-43 m from their own entry were sent to the other bunker / the gate)
    gate_dead = {}
    def _gd(gi_):   # deaths at / just behind a gate
        if gi_ not in gate_dead:
            gc_ = breach.gates[gi_]["c"]; gate_dead[gi_] = sum(1 for t_, x_, z_ in lr_deaths.get(team, ()) if now - t_ < LR_DEATH_S and math.hypot(x_ - gc_[0], z_ - gc_[1]) < LR_DEATH_R)
        return gate_dead[gi_]
    for q in best:
        if q[0] > c0 * LR_DETOUR_F + LR_DETOUR_M: continue
        load = sum(1 for t_, tm_, cp_, gk_, j_ in lr_choice if tm_ == team and cp_ == pl["cp"] and gk_ == q[1] and j_ != i and now - t_ < LR_LOAD_S)
        dead = sum(1 for t_, x_, z_ in lr_deaths.get(team, ()) if now - t_ < LR_DEATH_S and math.hypot(x_ - q[2], z_ - q[3]) < LR_DEATH_R)
        xtra_ = 0.0   # v59z218: queue and losses of a gate this passage is / goes through
        skip_ = False
        if breach is not None:
            if isinstance(q[1], str): gi_ = int(q[1][1:]); xtra_ = LR_QUEUE_M * 3.0 / breach.gate_width(gi_) * _gate_queue(gi_, team, q[2], q[3]); dead = max(dead, _gd(gi_))   # (a one-man gap queues 3 x as hard as a 3-man one)
            else:
                ch_ = None
                try: ch_ = NAV.coarse_chain(q[6], kb)
                except Exception: ch_ = None
                on_ = _lr_gates_on(f, q[7])
                for gi_, g_, w_ in breach.gates_open():
                    if gi_ in on_ or ch_ and any(abs(NAV.x0 + c_ % NAV.w - g_["c"][0]) < LR_VIA_M and abs(NAV.z0 + c_ // NAV.w - g_["c"][1]) < LR_VIA_M for c_ in ch_):
                        xtra_ += LR_QUEUE_M * 3.0 / breach.gate_width(gi_) * _gate_queue(gi_, team, b["x"], b["z"]) + LR_DEATH_M * min(LR_DEATH_CAP, _gd(gi_)); ctx.inc("lr_via_gate")
                        if q is not own and any(isinstance(z_[1], str) for z_ in best): skip_ = True   # it shares the gate's choke (Omaha link 29 is reached only through it): relieves nothing, the gate itself is the choice
        if skip_: ctx.inc("lr_via_gate_skip"); continue
        cand.append((q[0] + LR_LOAD_M * load + LR_DEATH_M * min(LR_DEATH_CAP, dead) + xtra_ + random.uniform(0.0, LR_JITTER_M), q, load, dead))
    if len(cand) < 2: pl["lr"] = dict(done=True, t=now, fid=id(NAV.field.get(pl["cp"]))); return
    pick = min(cand, key=lambda c_: c_[0]); q = pick[1]
    lr_choice[:] = [c_ for c_ in lr_choice if now - c_[0] < LR_LOAD_S and c_[4] != i] + [(now, team, pl["cp"], q[1], i)]
    other = q[1] != own[1]
    if other:
        pl["lr"] = dict(done=False, t=now, fid=id(f), gk=q[1], li=q[4], cell=q[5], x=NAV.x0 + q[5] % NAV.w + 0.5, z=NAV.z0 + q[5] // NAV.w + 0.5, st={},
                        tmax=now + LR_WALK_S + 0.6 * math.hypot(NAV.x0 + q[5] % NAV.w + 0.5 - b["x"], NAV.z0 + q[5] // NAV.w + 0.5 - b["z"]))
    else: pl["lr"] = dict(done=True, t=now, fid=id(NAV.field.get(pl["cp"])))
    ctx.inc("lr_pick_other" if other else "lr_pick_own")
    if ctx.stats.get("lr_log", 0) < 150:
        ctx.inc("lr_log")
        ctx.log(f"LINKROUTE bot{i} t{team} {pl['cp']} from ({b['x']:.0f},{b['z']:.0f}): " + ", ".join(f"({c_[1][2]:.0f},{c_[1][3]:.0f}) {c_[1][0]:.0f} m load {c_[2]} lost {c_[3]}" for c_ in cand)
                + f" -> ({q[2]:.0f},{q[3]:.0f}){' INSTEAD of its route via (%.0f,%.0f)' % (own[2], own[3]) if other else ' (its route)'}")

# s8t474 UNDERWAY (rules at brainlib/nav.py UNDERWAY_ON; switch underway): a route through a passage under a deck (NAV.under_li) - he walks to its
# start cell, then straight to its other end on foot (pl 'uw'); the under-deck walk-out, deck guard and DECKEDGE leave him alone meanwhile. Through ->
# the passage is known good (link_rec); timeout / out of use -> link_failed as a building link. [D] values.
UW_START_M, UW_ARRIVE_M, UW_T0_S, UW_S_PER_M = 2.0, 1.5, 6.0, 1.0
def _uw_step(i, b, pl, now):
    """s8t474 UNDERWAY: -> True while the passage walk drives him this tick"""
    u = pl["uw"]; gx_, gz_ = u["g"]
    if math.hypot(gx_ - b["x"], gz_ - b["z"]) < UW_ARRIVE_M:
        pl.pop("uw", None); pl.pop("blocked", None); ctx.inc("uw_done"); link_rec.setdefault(u["li"], {"ok": -1e9, "bad": [], "off": None}).update(ok=now, bad=[])
        if ctx.rn("uwlog") < 60: ctx.inc("uwlog"); ctx.log(f"UNDERWAY bot{i} through passage {u['li']} under the deck in {now - u['t0']:.1f} s at ({b['x']:.1f},{b['z']:.1f})")
        return False
    if now - u["t0"] > u["tmax"] or u["li"] in NAV.link_bad:
        why_ = "out of use" if u["li"] in NAV.link_bad else "timeout"; pl.pop("uw", None); ctx.inc("uw_fail")
        if why_ == "timeout": link_failed(u["li"], i, why_, now)
        if ctx.rn("uwlog") < 60: ctx.inc("uwlog"); ctx.log(f"UNDERWAY bot{i} passage {u['li']} {why_} after {now - u['t0']:.1f} s at ({b['x']:.1f},{b.get('y') or 0:.1f},{b['z']:.1f}), {math.hypot(gx_ - b['x'], gz_ - b['z']):.1f} m short of ({gx_:.1f},{gz_:.1f})")
        return False
    pl["target"] = (gx_, gz_); pl.pop("wp2d_pts", None); pl["br"] = "underway"; mover.step(i, b, pl, now); ctx.inc("uw_ticks"); return True

VBR_NEAR_M, VBR_S = 12.0, 6.0   # [D]
def _own_floor(i, b, pl, now, li_, ca_, cb_):
    """s8t509 OWNFLOOR (rules in brainlib/ownfloor.py): he stands at passage li_'s start cell ca_ on another floor -> True: a building walk on his own floor has begun"""
    if math.hypot(NAV.x0 + ca_ % NAV.w + 0.5 - b["x"], NAV.z0 + ca_ // NAV.w + 0.5 - b["z"]) >= BLD_START_M or not own_floor.refused(i, ca_, now): return False
    f = NAV.field.get(pl.get("cp")); fl_ = b["y"] - nav3d_mod.FOOT_UP; tm_ = hits.team.get(i); G = nav3d.pg
    if f is None: return False
    L_ = NAV.links[li_]; key_ = (tm_, pl.get("cp"))
    try: r = own_floor.way(G, NAV, f, b["x"], fl_, b["z"], ca_, cb_, L_[4] if L_[0] == ca_ else L_[3], nav3d.blk(tm_), key_, now)
    except Exception as e_:
        ctx.inc("ofl_exc"); r = None
        if ctx.stats["ofl_exc"] <= 3: ctx.log(f"OWNFLOOR failed {e_!r}")
    if r is None:
        n_ = 0
        for o_, c_, l_ in NAV.ladj.get(ca_, ()):
            q_ = NAV.links[l_]
            if l_ not in NAV.link_bad and abs(fl_ - G.p(q_[3] if q_[0] == ca_ else q_[4])[1]) >= LINK_FLOOR_M: n_ += 1 if link_failed(l_, i, "starts on another floor", now) else 0
        ctx.inc("ofl_none")
        if ctx.stats["ofl_none"] <= 30: ctx.log(f"OWNFLOOR bot{i} {pl.get('cp')} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): passage {li_} starts on another floor, no way from his - {n_} passages of this cell out of use")
        return False
    g_ = G.p(r["node"]); pl["bld"] = dict(li=li_, goal=(g_[0], g_[1], g_[2]), a=None, t0=now, tmax=BLD_T0_S + BLD_S_PER_M * r["L"], up=False, cb=r["cell"], own=(key_, ca_, cb_, round(fl_)))
    pl["bw"] = {"phase": "3d"}; bld_active[i] = (li_, now, pl, b["x"], b["z"]); ctx.inc("ofl_" + r["kind"])
    if ctx.rn("ofllog") < 60: ctx.inc("ofllog"); ctx.log(f"OWNFLOOR bot{i} {pl.get('cp')} at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}): passage {li_} starts on another floor -> {'down to its end' if r['kind'] == 'link' else 'on his floor'} ({g_[0]:.1f},{g_[1]:.1f},{g_[2]:.1f}) {r['L']:.0f} m")
    return True
def _link_enter(i, b, pl, now, li_, ca_, cb_):
    """v49a: the building walker takes link li_ from cell ca_ to cell cb_ when the bot stands at ca_ (s8t506: a function, the flank lanes use it too) -> True"""
    L_ = NAV.links[li_]
    an0_ = nav3d.pg.p(L_[3] if L_[0] == ca_ else L_[4]); fl_ok_ = not CLIMB_KEEP or b.get("y") is None or abs(b["y"] - nav3d_mod.FOOT_UP - an0_[1]) < LINK_FLOOR_M   # v59z220: from the link's own floor only
    if not fl_ok_:
        ctx.inc("bld_other_floor")
        if own_floor is not None and _own_floor(i, b, pl, now, li_, ca_, cb_): return True   # s8t509 OWNFLOOR
    if fl_ok_ and math.hypot(NAV.x0 + ca_ % NAV.w + 0.5 - b["x"], NAV.z0 + ca_ // NAV.w + 0.5 - b["z"]) < BLD_START_M:
        gn_ = L_[4] if L_[0] == ca_ else L_[3]; gp_ = nav3d.pg.p(gn_); an_ = an0_
        rec_ = [t_ for t_ in bld_recent.get((i, li_), []) if now - t_ < BLD_LOOP_S] + [now]; bld_recent[(i, li_)] = rec_
        if len(rec_) >= BLD_LOOP_N:   # v49m: the same bot entered this link BLD_LOOP_N times in BLD_LOOP_S (re-planned at the door) -> link off
            if link_failed(li_, i, f"entered it {len(rec_)}x in {BLD_LOOP_S:.0f} s", now): ctx.inc("bld_loop_bad"); ctx.log(f"BLD link {li_} disabled: bot{i} entered it {len(rec_)}x in {BLD_LOOP_S:.0f} s") if ctx.stats["bld_loop_bad"] <= 30 else None
            bld_recent[(i, li_)] = []
        pl["bld"] = dict(li=li_, goal=(gp_[0], gp_[1], gp_[2]), a=(an_[0], an_[1], an_[2]), t0=now, tmax=BLD_T0_S + BLD_S_PER_M * NAV.link_slow.get(li_, L_[2]) / 10.0, up=L_[5], cb=cb_, ca=ca_, at=(b["x"], b["z"]))
        pl["bw"] = {"phase": "3d"}; ctx.inc("bld_start"); ctx.inc("bld_start_up" if L_[5] else "bld_start_ground")   # straight to the building walker
        bld_active[i] = (li_, now, pl, b["x"], b["z"])   # v49l
        if ctx.rn("bldlog") < 80: ctx.inc("bldlog"); ctx.log(f"BLD bot{i} enters link {li_} ({L_[2] / 10:.0f} m{' upstairs' if L_[5] else ''}) at ({b['x']:.1f},{b['z']:.1f}) -> ({gp_[0]:.1f},{gp_[1]:.1f},{gp_[2]:.1f})")
        return True
    return False

def _via_bridge(i, b, pl, now):
    """s8t506 BRIDGELANE (rules in lanes.py): at the end of his flank path stands the bridge (a link) - on to it; the rest of the way is planned on the far side -> True while it drives him"""
    li_, ca_, cb_ = pl["via_br"]; ax_, az_ = NAV.x0 + ca_ % NAV.w + 0.5, NAV.z0 + ca_ // NAV.w + 0.5; d_ = math.hypot(ax_ - b["x"], az_ - b["z"]); t_ = pl.setdefault("vbr_t", now)
    if li_ not in NAV.link_bad and d_ >= BLD_START_M and d_ < VBR_NEAR_M and now - t_ < VBR_S: pl["target"] = (ax_, az_); pl.pop("wp2d_pts", None); pl["br"] = "vbridge"; mover.step(i, b, pl, now); return True
    pl["via_br"] = None; pl["via_path"] = None; pl.pop("vbr_t", None); pl.pop("via_st", None)
    if li_ not in NAV.link_bad and d_ < BLD_START_M and BLD_ROUTES and nav3d.pg is not None and _link_enter(i, b, pl, now, li_, ca_, cb_):
        pl["via_t"] = pl["bld"]["t0"] + pl["bld"]["tmax"] + 10.0 + 0.6 * math.hypot(pl["via"][0] - b["x"], pl["via"][1] - b["z"]); ctx.inc("lane_bridge_enter"); return True
    pl["via_nobr"] = True; ctx.inc("lane_bridge_drop"); return False

def _lr_walk(i, b, pl, now):
    """v59z207: walk to the chosen passage's entry -> True while walking there this tick; at the entry the link's building walk is forced (lr_force)"""
    lr_ = pl["lr"]
    if math.hypot(lr_["x"] - b["x"], lr_["z"] - b["z"]) < BLD_START_M:
        if lr_["li"] is None: lr_["done"] = True; lr_["t"] = now; ctx.inc("lr_gate_reached"); return False   # v59z218: at the gate - its field takes over (lanes: _gate_lane)
        L_ = NAV.links[lr_["li"]]; cb_ = L_[1] if L_[0] == lr_["cell"] else L_[0]
        pl["lr_force"] = (lr_["li"], lr_["cell"], cb_, now); lr_["done"] = True; lr_["t"] = now; ctx.inc("lr_reached"); return False
    if now > lr_["tmax"] or pl.get("blocked") or lr_["li"] in NAV.link_bad:
        lr_["done"] = True; lr_["t"] = now; ctx.inc("lr_drop")
        if ctx.rn("lr_drop") <= 30: ctx.log(f"LINKROUTE bot{i} {pl['cp']} gives up the walk to ({lr_['x']:.0f},{lr_['z']:.0f}) at ({b['x']:.1f},{b['z']:.1f}) - {'timeout' if now > lr_['tmax'] else 'blocked' if pl.get('blocked') else 'link bad'}")
        pl.pop("blocked", None); return False
    pr_ = NAV.path_to(lr_["st"], b["x"], b["z"], lr_["cell"], now, HUNT_WP_M)
    if pr_ == "wait": ctx.send(f"ctl {i} 0 0 {CTL_MS}"); ctx.inc("lr_path_wait"); return True
    if pr_ is None: lr_["done"] = True; lr_["t"] = now; ctx.inc("lr_nopath"); return False
    if col_wait(i, b, pl, now): return True
    pl["target"] = spread_wp(i, b, pl, pr_[0]); pl["br"] = "lroute"
    if pl["target"] == (pr_[0][0], pr_[0][1]): pl["wp2d_pts"] = pr_[1]
    else: pl.pop("wp2d_pts", None)
    mover.step(i, b, pl, now); ctx.inc("lr_walk_ticks"); return True

# v59z218 LANES THROUGH A BLOWN GATE (USER 2026-11-30 Omaha test 23:02: 'Left flank had a huge bottleneck around this rock and bots were not able to pass ...
# If need be, bots can simply run through the wire at this point and take a little damage'; rules and FACTS at breach.WIRE_CELL_PEN). A walker within GL_R
# of a blown gate whose way leads to the other side takes one of the lanes across its coil (breach.gate_lanes_of: the gap, then the wreck's wire): the
# least crowded - a man near / heading for a lane counts GL_MAN_M, a wire lane GL_WIRE_M more, so the gap first -, kept until he is through; he runs
# straight at it and 2-3 m out behind it. A man who stands still inside the coil for GATE_STAY_S (shot at, a fight, a push) is sent on out the side his
# way leads, whatever his plan (GATEOUT; the wire costs ~4.6 health a second)
GL_ON = _flag("gatelanes", True)   # switch gatelanes '0' = off
GL_R, GL_MAN_M, GL_WIRE_M, GL_LANE_R, GL_KEEP_S, GL_FAIL_S, GL_BAIL_S = 11.0, 3.0, 3.0, 2.5, 8.0, 7.0, 4.0
GATE_STAY_S, GATE_MOVE_M = 0.9, 0.8
gl_use = {}        # bot -> (gate, lane index, t chosen, side sign: +1 = crossing toward the coil's local +x)
gl_bad = {}        # bot -> t of a lane given up (no new lane for GL_BAIL_S)
gate_stay = {}     # bot -> [t of the last move, x, z]

def _gl_dest(pl, b):
    """v59z218: a point well on along the bot's way: the passage it walks to, else 18 steps down its point's field"""
    lr_ = pl.get("lr")
    if lr_ and not lr_.get("done") and lr_.get("li") is not None: return (lr_["x"], lr_["z"])
    f = NAV.field.get(pl.get("cp"))
    if f is None: return None
    k = _field_descend(f, b["x"], b["z"], 18)
    return None if k is None else (NAV.x0 + k % NAV.w + 0.5, NAV.z0 + k // NAV.w + 0.5)

def _gate_lane(i, b, pl, now):
    """v59z218: lane run of a walker near a blown gate -> True when it drove the bot this tick"""
    if not GL_ON or breach is None or NAV is None: return False
    gi = breach.gate_near(b["x"], b["z"], GL_R)
    if gi is None:
        if i in gl_use: gl_use.pop(i, None)
        return False
    if now - gl_bad.get(i, -1e9) < GL_BAIL_S: return False
    lx, lz = breach.gate_local(gi, b["x"], b["z"])
    if not -8.0 < lz < 8.0: return False
    u = gl_use.get(i)
    if u is None or u[0] != gi:
        c_ = pl.get("gl_dst")   # the way on (18 steps down the field) is looked up once per 0.7 s
        if c_ is None or now - c_[0] > 0.7: c_ = pl["gl_dst"] = (now, _gl_dest(pl, b))
        dst = c_[1]
        if dst is None: return False
        dx, _dz = breach.gate_local(gi, dst[0], dst[1])
        if abs(lx) < 0.4 or lx * dx >= 0 or abs(dx) < 1.2: return False   # already in the opening, or the way does not lead across
        lanes_ = breach.gate_lanes_of(gi)
        if not lanes_: return False
        s = 1.0 if lx < 0 else -1.0; best = None
        for n, L in enumerate(lanes_):
            ent = (L["a"] if s > 0 else L["b"])[-1]   # the outer end on the bot's side
            if not NAV._clear(b["x"], b["z"], L["x"], L["z"]) and not NAV._clear(b["x"], b["z"], ent[0], ent[1]): continue
            occ = 0
            for j, bj in ctx.bots.items():
                if j == i or bj.get("kind") != 2 or bj.get("x") is None or bj.get("veh") not in (None, "0x00000000", "0") or hits.team.get(j) != hits.team.get(i): continue
                uj = gl_use.get(j)
                if (uj is not None and uj[0] == gi and uj[1] == n and now - uj[2] < GL_KEEP_S) or math.hypot(bj["x"] - L["x"], bj["z"] - L["z"]) < GL_LANE_R: occ += 1
            sc = GL_MAN_M * occ + (GL_WIRE_M if L["wire"] else 0.0) + 0.5 * math.hypot(b["x"] - L["x"], b["z"] - L["z"]) + 0.01 * (i % 7)
            if best is None or sc < best[0]: best = (sc, n)
        if best is None: return False
        u = gl_use[i] = (gi, best[1], now, s); pl["gl_t0"] = now; pl["gl_i"] = 0; ctx.inc("gl_wire" if lanes_[best[1]]["wire"] else "gl_gap")
    lanes_ = breach.gate_lanes_of(gi); L = lanes_[u[1]]; s = u[3]
    poly = (list(reversed(L["a"])) if s > 0 else list(reversed(L["b"]))) + (L["b"][1:] if s > 0 else L["a"][1:])   # outer end on the bot's side ... lane cell ... outer end beyond
    prog = lx * s   # < 0 before the coil, > 0 behind it
    if prog > 1.8 or math.hypot(poly[-1][0] - b["x"], poly[-1][1] - b["z"]) < 0.9:
        gl_use.pop(i, None); ctx.inc("gl_through"); gl_bad[i] = now; return False   # through: no new lane for GL_BAIL_S
    if now - pl.get("gl_t0", now) > GL_FAIL_S:
        gl_use.pop(i, None); gl_bad[i] = now; ctx.inc("gl_giveup"); return False
    n = pl.get("gl_i", 0)
    while n + 1 < len(poly) and (math.hypot(poly[n][0] - b["x"], poly[n][1] - b["z"]) < 0.8 or NAV._clear(b["x"], b["z"], poly[n + 1][0], poly[n + 1][1])): n += 1
    if n == 0 and not NAV._clear(b["x"], b["z"], poly[0][0], poly[0][1]):
        k_ = next((m for m in range(len(poly)) if NAV._clear(b["x"], b["z"], poly[m][0], poly[m][1])), None)
        if k_ is None: gl_use.pop(i, None); gl_bad[i] = now; ctx.inc("gl_noway"); return False
        n = k_
    pl["gl_i"] = n; pl["target"] = poly[n]; pl["br"] = "gatelane"; pl.pop("wp2d_pts", None); mover.step(i, b, pl, now); ctx.inc("gl_ticks")
    return True

def _gate_out(i, b, pl, now):
    """v59z218: a man standing still inside a blown gate's coil is sent on out -> True when it drove the bot this tick"""
    if not GL_ON or breach is None: return False
    q = breach.in_gate(b["x"], b["z"], 0.2)
    if q is None: gate_stay.pop(i, None); return False
    e = gate_stay.get(i)
    if e is None or math.hypot(b["x"] - e[1], b["z"] - e[2]) > GATE_MOVE_M: gate_stay[i] = [now, b["x"], b["z"]]; return False
    if now - e[0] < GATE_STAY_S: return False
    gi, lx, lz = q; lanes_ = breach.gate_lanes_of(gi)
    if not lanes_: return False
    L = min(lanes_, key=lambda L_: abs(L_["lz"] - lz)); s = 0.0
    if pl: 
        dst = _gl_dest(pl, b) if NAV is not None and pl.get("cp") in NAV.cps else None
        if dst is not None: s = math.copysign(1.0, breach.gate_local(gi, dst[0], dst[1])[0])
    if not s: s = 1.0 if lx >= 0 else -1.0   # no way known: the nearer side
    ext = (L["b"] if s > 0 else L["a"])[-1]
    err = wrap(math.degrees(math.atan2(ext[0] - b["x"], ext[1] - b["z"])) - b.get("hd", 0.0))
    ctx.send(f"ctl {i} {1.0 if abs(err) < 45 else 0.0:.2f} {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); ctx.send(f"mv {i} {ext[0]:.2f} {ext[1]:.2f} 1 400"); mover._wake(i, b)
    if now - e[0] > 3.0 and now - pl_jump.get(i, -1e9) > 1.5: pl_jump[i] = now; ctx.send(f"jump {i} 150"); ctx.inc("gate_out_jump")
    ctx.inc("gate_out_ticks")
    if ctx.stats["gate_out_ticks"] % 50 == 1 and ctx.stats.get("gate_out_log", 0) < 60: ctx.inc("gate_out_log"); ctx.log(f"GATEOUT bot{i} t{hits.team.get(i)} stands {now - e[0]:.1f} s inside the coil of gate {gi} at ({b['x']:.1f},{b['z']:.1f}) -> out to ({ext[0]:.1f},{ext[1]:.1f})")
    return True
pl_jump = {}

# v59z209 STAGE AT THE DOOR (USER 2026-11-29 Omaha quick test 17:20: 'Once the allied bots capture the beach on this map, their goal should be to all go
# through the bunkers/left flank route and get above the beach asap. No allied bots should stay loitering on the beach and they all should get up the
# bluffs as quickly as possible'). FACTS [V bf42brain.log 17:20-17:28 + replay_20261129-172022, session scratchpad rep_loiter.py]: the beach fell
# 17:21:53, the doors were blown 17:23:30 / 17:23:59, the gate coil 86 17:24:29; until then an attacker on the beach had no walking route to any inland
# point (nav.py REGRID_BUDGET_S) -> OBJNOWAY ('other points for 15 s') and the own pick fell back to the beach / the west bunker's beach side: 9-27
# Allied soldiers stood on the beach in every 30 s window. RULES [D]: an attacker (OBJ to a point not its team's) of the map's attacking team (its first
# commander picture had fewer own points than enemy points: commander.started_behind - in the sim Axis men walked 214 m from commandpost to wait at the
# gate for the Allied-held west bunker) with no route on the walking map
# while an enemy door / wire gate stands (brainlib/breach.py stage_spots: doors first, a gate only with no door left) walks to a spot STAGE_OUT_M
# outside it (spread along the wall, STAGE_LOAD_M per man already there) and waits there crouched - no 'other point'; the route takes over the
# moment the point's field has one again (the field rebuild after the blast). A spot it cannot walk to -> the next one; none -> OBJNOWAY as before
STG_ON = _flag("breachstage", True)   # switch breachstage '0' = off
STG_HOLD_M, STG_REDO_S, STG_LOG_N = 3.0, 20.0, 80
stage_last = {}   # bot -> (target key, time) of its last staging pick (log once per door / STG_REDO_S)
def _stage_walk(i, b, pl, now):
    """v59z209 (rules at STG_ON): bot i has no route to pl['cp'] -> walk to / wait at the staging spot of a standing enemy door / gate -> True while it does"""
    team = hits.team.get(i); st_ = pl.get("stage")
    if st_ is not None and (not breach.target_up(st_["tk"]) or now - st_["t"] > STG_REDO_S):
        pl.pop("stage", None); st_ = None
    if st_ is None:
        load = {}
        for j_, p_ in ctx.plan.items():
            s_ = p_.get("stage") if j_ != i and hits.team.get(j_) == team else None
            if s_: load[s_["tk"]] = load.get(s_["tk"], 0) + 1
        bad_ = pl.get("stage_bad") or set()
        for sc_, sx_, sz_, tk_, nm_ in breach.stage_spots(team, b["x"], b["z"], i, load):
            if tk_ in bad_: continue
            k_ = NAV.open_k(sx_, sz_, 4)
            if k_ is None: continue
            st_ = pl["stage"] = dict(tk=tk_, x=NAV.x0 + k_ % NAV.w + 0.5, z=NAV.z0 + k_ // NAV.w + 0.5, k=k_, t=now, ps={}, name=nm_)
            ctx.inc("stage_start"); sl_ = stage_last.get(i); stage_last[i] = (tk_, now)
            if sl_ is not None and sl_[0] == tk_ and now - sl_[1] < STG_REDO_S: ctx.inc("stage_resume")   # the same door after a fight / heal broke the plan - not logged again
            elif ctx.stats["stage_start"] <= STG_LOG_N or ctx.stats["stage_start"] % 200 == 0:
                ctx.log(f"STAGE bot{i} t{team} {pl['cp']} from ({b['x']:.1f},{b['z']:.1f}): no route while {nm_} stands -> waits at ({st_['x']:.1f},{st_['z']:.1f}), "
                        f"{math.hypot(st_['x'] - b['x'], st_['z'] - b['z']):.0f} m, {load.get(tk_, 0)} team-mates there (#{ctx.stats['stage_start']})")
            break
        if st_ is None: return False
    if math.hypot(st_["x"] - b["x"], st_["z"] - b["z"]) < STG_HOLD_M:
        ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); pl["st_t"] = now   # st_t: the OBJ walk's stand-up rule waits
        if b.get("pose") not in (1, 2): ctx.set_pose(i, "crouch")
        ctx.inc("stage_hold"); return True
    pr_ = NAV.path_to(st_["ps"], b["x"], b["z"], st_["k"], now, HUNT_WP_M)
    if pr_ == "wait": ctx.send(f"ctl {i} 0 0 {CTL_MS}"); ctx.inc("stage_path_wait"); return True
    if pr_ is None:
        pl.setdefault("stage_bad", set()).add(st_["tk"]); pl.pop("stage", None); ctx.inc("stage_nopath"); return _stage_walk(i, b, pl, now) if len(pl["stage_bad"]) < 4 else False
    if col_wait(i, b, pl, now): return True
    pl["target"] = spread_wp(i, b, pl, pr_[0]); pl["br"] = "stage"
    if pl["target"] == (pr_[0][0], pr_[0][1]): pl["wp2d_pts"] = pr_[1]
    else: pl.pop("wp2d_pts", None)
    mover.step(i, b, pl, now); ctx.inc("stage_walk_ticks"); return True

def on_floor(b):
    """v59z220: soldier b stands on a building's upper floor (building-map node under it, 2.5 m+ over the terrain, no bridge deck)"""
    if b.get("terr") is None or b.get("y") is None or b["y"] - nav3d_mod.FOOT_UP - b["terr"] < 2.5: return False
    G = getattr(nav3d, "pg", None) if NAV3D else None
    if G is None: return False
    k_ = NAV._k(b["x"], b["z"]) if NAV is not None else None
    if k_ is not None and k_ in (getattr(NAV, "deck", None) or ()): return False
    return G.nearest(b["x"], b["y"] - nav3d_mod.FOOT_UP, b["z"], 1.0, 1.2) is not None
ctx.on_floor = lambda b_: CLIMB_KEEP and on_floor(b_)
def _dp_beyond(i, b, cp, dp, now):
    """v59z220: squad position dp (commander.def_pos) is no place to walk straight to: an attacker's (fire team / siege, or a point his team does not own)
    while he stands on a building's upper floor, or with a through-building link between him and it on his way to cp (the point's field: the link's
    exit is not nearer the point than the position)"""
    if not CLIMB_KEEP or NAV is None or cp not in NAV.field or str(dp[4]).startswith("ORDER"): return False
    if cps.owner.get(cp) == hits.team.get(i) and not str(dp[4]).startswith(("FM", "SIEGE")): return False
    c_ = dpb_cache.get(i)
    if c_ is not None and now - c_[0] < 2.0 and math.hypot(c_[1] - b["x"], c_[2] - b["z"]) < 2.0 and math.hypot(c_[3] - dp[0], c_[4] - dp[1]) < 1.0: return c_[5]
    r_ = False
    if on_floor(b): r_ = True
    else:
        f = NAV.field[cp]; kb = NAV.open_k(b["x"], b["z"]); kt = NAV.open_k(dp[0], dp[1], 5)
        if kb is not None and kt is not None and f[kb] != 65535 and f[kt] != 65535 and f[kb] > f[kt]:
            cur = kb; w, h = NAV.w, NAV.h
            for _ in range(220):
                ln_ = NAV.link_next(f, cur)
                if ln_: r_ = f[ln_[0]] >= f[kt] - 50; break   # the way goes through a building first
                if f[cur] <= f[kt]: break
                best = NAV.down(f, cur)   # v59z222
                if best == cur: break
                cur = best
    dpb_cache[i] = (now, b["x"], b["z"], dp[0], dp[1], r_); ctx.inc("dp_beyond" if r_ else "dp_straight"); return r_
obj_stepped = set()   # v59z180: bots objective_step ran for in this tick (the end-of-tick sweeps skip them - see tick)
def _driven(i):
    """s8t481 SWEEPSKIP (rule at SWEEPSKIP_ON): bot i got its move this tick from a step that bypasses objective_step - no sweep re-drive"""
    if SWEEPSKIP_ON: obj_stepped.add(i); ctx.inc("obj_sweep_driven")
def objective_step(i, b, pl, now):
    obj_stepped.add(i)
    posedbg(i, b, pl, now, "tick")
    if b.get("seated") == 1: return
    if pl and pl.get("state") == "OBJ" and not pl.get("bld") and not pl.get("climb") and commander is not None and commander.ordered(i, now) and now - pl.get("od_chk", 0.0) >= 1.0 \
            and not (NAV is not None and getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b.get("y"))):   # v59z219: a man walking to his objective turns to the player
        pl["od_chk"] = now; q_ = _def_pos(i, now); hw_ = hold_wet.get(i)
        if q_ is not None and str(q_[4]).startswith("ORDER") and math.hypot(q_[0] - b["x"], q_[1] - b["z"]) < ORDER_DIRECT_M and not (hw_ and now - hw_[2] < HOLD_WET_S and math.hypot(q_[0] - hw_[0], q_[1] - hw_[1]) <= HOLD_WET_M):
            release(i); ctx.plan.pop(i, None); pl = None; ctx.inc("obj_order_turn")
    if _trail_step(i, b, pl, now, False): return   # s8t436 FOLLOWSWIM
    pl = ctx.plan.get(i) if pl and pl.get("trail") else pl
    if CREW_ON and VEH_ON and crew.wet_hold(i, b, pl, now): return   # v59z162 WETHOLD: no swimming a sea crossing while the team has boats / transport planes
    if i in goto_bots and hits.team.get(i) in (1, 2):   # v47b test mode: whatever the objective state
        if not pl or pl.get("state") != "OBJ":
            if pl: release(i)
            pl = ctx.plan[i] = dict(state="OBJ", cp="goto3d", t0=now, target=None, why="GOTO3D test")
        goto_step(i, b, pl, now); return
    if pl and (pl.get("state") == "OBJ" or (pl.get("state") == "OBJHOLD" and not pl.get("at_slot") and i not in idle_crouched)) and b.get("pose") in (1, 2) and now - pl.get("st_t", 0) > 1.5:   # v44a: a holder at its slot stays crouched; v53h: so does an idle one
        # v41i EXE FACTS (native pose controller 0x7438E0, current pose vt[0x9C] 1/2/3 vs desired B+0x22C): Crouch (slot 29) is HELD
        # (crouched while 1); Lie (slot 28) is a PRESS toggle (prone -> stand: Lie 1 for one tick, then 0; re-press timer). a29: holding
        # Lie/Crouch at 0 (fighter.stand) left 34% of travel ticks prone.
        pl["st_t"] = now
        if b.get("pose") == 1: fighter.stand(i); ctx.inc("obj_stand_crouch")
        else:
            ctx.set_pose(i, "stand")   # v41m (DLL v86): game pose controller (the brain's own Lie press was overwritten, c1 pin)
            ctx.inc("obj_stand_prone"); posedbg(i, b, pl, now, "press")
    if not pl or pl["state"] not in ("OBJ", "OBJHOLD"):
        if pl: release(i); ctx.plan.pop(i, None)
        od_ = _def_pos(i, now) if commander is not None and commander.ordered(i, now) else None   # v59z219: a man under a player's order obeys without an objective too
        if od_ is not None and str(od_[4]).startswith("ORDER") and NAV is not None and NAV.cps and math.hypot(od_[0] - b["x"], od_[1] - b["z"]) < ORDER_DIRECT_M:
            pl = ctx.plan[i] = dict(state="OBJHOLD", cp=min(NAV.cps, key=lambda c_: math.hypot(NAV.cps[c_][0] - b["x"], NAV.cps[c_][1] - b["z"])), t0=now, target=None, why="player order")
            ctx.inc("obj_order_direct"); hold_enter(i, b, pl, now); return
        nf_ = objnone_t.get(i)   # v59z15 (s8t44 profile: objective_pick = 44 % of the brain's time - 112,990 failed picks vs 55 good ones, bots on ships
        if nf_ and now - nf_[0] < OBJNONE_RETRY_S and math.hypot(b["x"] - nf_[1], b["z"] - nf_[2]) < 5.0: ctx.inc("obj_pick_skip"); _offmap_walk(i, b, now); return   # retried every tick, each an 8 m open-cell search)
        pk = objective_pick(i, b, now)
        if not pk: objnone_t[i] = (now, b["x"], b["z"])
        else: objnone_t.pop(i, None)
        if not pk:
            ctx.inc("obj_pick_none")   # v58z2: a bot left with no objective (s7t49 bot28: 140 s, nothing logged)
            if ctx.stats["obj_pick_none"] <= 20 or ctx.stats["obj_pick_none"] % 500 == 0: ctx.log(f"OBJNONE bot{i} t{hits.team.get(i)} at ({b['x']:.1f},{b.get('y', 0):.1f},{b['z']:.1f}): no objective reachable on the walking map")
            for cp in CAPTURABLE: obj_held.pop((i, cp), None)
            _offmap_walk(i, b, now)
            return
        dp_ = _def_pos(i, now)   # v59z101: not while its squad position is given up
        if dp_ is not None and math.hypot(dp_[0] - b["x"], dp_[1] - b["z"]) < (ORDER_DIRECT_M if str(dp_[4]).startswith(("ORDER", "FM", "SIEGE")) else DEF_DIRECT_M) and not _dp_beyond(i, b, pk[1], dp_, now):   # v59z220 (not through / out of a building); v59z47: fire-team positions too   # v59z40 (v59z42: player orders from farther): a squad defender near its defence position goes there, not to the point
            pl = ctx.plan[i] = dict(state="OBJHOLD", cp=pk[1], t0=now, target=None, why=f"squad defence of {pk[1]}")
            ctx.inc("obj_defpos_direct"); hold_enter(i, b, pl, now); return
        pl = ctx.plan[i] = dict(state="OBJ", cp=pk[1], t0=now, target=None, why=f"objective {pk[1]} ({pk[0]:.0f} m walk)")
        ctx.__dict__.setdefault("last_obj", {})[i] = pk[1]   # v53w: open-ground fights zig-zag toward this objective (fight.open_move)
        lm = lane_mem.get(i)
        if LANES and lm and lm[0] == pk[1] and now - lm[3] < LANE_KEEP_S:
            # v45b (la1: fights restart OBJ and the lane was re-chosen each time - bot25 main/left/main/right to Railroads): keep it
            pl["lane"] = lm[1]; ctx.inc("lane_kept")
            if lm[2] and not lm[4]:
                pl["via"] = lm[2]; pl["via_t"] = now + 10.0 + 0.6 * math.hypot(lm[2][0] - b["x"], lm[2][1] - b["z"])
                fm_ = flank_meta.get(i)   # v48z11: the kept flank's bookkeeping for flank_decide / arrival bearing
                if fm_ and fm_[0] == pk[1]: pl["lane_brg"], pl["via_ang"], pl["via_len0"] = fm_[1], fm_[2], fm_[3]
        elif LANES and hits.team.get(i) in (1, 2) and commander is not None and not _cmdmod.SQUAD_LOOSE and not _cmdround(i, b, pk[1]) and (lambda L_: L_ is not None and L_ != i and lane_mem.get(L_) and lane_mem[L_][0] == pk[1] and now - lane_mem[L_][3] < LANE_KEEP_S)(commander.leader_of(i)):
            # v59z38: a squad member takes its leader's lane and flank point (one route per squad)
            lm_ = lane_mem[commander.leader_of(i)]; pl["lane"] = lm_[1]; ctx.inc("lane_squad")
            lane_mem[i] = [pk[1], lm_[1], lm_[2], now, False]
            if lm_[2] and not lm_[4]: pl["via"] = lm_[2]; pl["via_t"] = now + 10.0 + 0.6 * math.hypot(lm_[2][0] - b["x"], lm_[2][1] - b["z"]); pl["via_len0"] = math.hypot(lm_[2][0] - b["x"], lm_[2][1] - b["z"])
        elif LANES and hits.team.get(i) in (1, 2):
            ln, via, info = lanes.choose(i, b, pk[1], hits.team.get(i)); pl["lane"] = ln; ctx.inc("lane_" + ln)
            lane_mem[i] = [pk[1], ln, via, now, False]
            if ln == "main" and "pending" in info: pl["lane_retry"] = now + LANE_RETRY_S; lane_mem.pop(i, None)   # v48z8: flank fields still being built
            if via:
                pl["via"] = via; pl["via_path"] = lanes.paths.pop(i, None); pl["via_br"] = lanes.bridge.pop(i, None); pl["via_t"] = now + 10.0 + 0.6 * _plen(b, pl.get("via_path"), via)   # DESIGN deadline; v48z9 path length
                pl["via_len0"] = _plen(b, pl.get("via_path"), via); pl["via_ang"] = lanes.meta.get(i, (0.0, 0.0))[1]; pl["lane_brg"] = lanes.meta.get(i, (None, 0))[0]; flank_meta[i] = (pl["cp"], pl["lane_brg"], pl["via_ang"], pl["via_len0"])   # v48z11
            if ctx.stats.get("lane_log", 0) < 150: ctx.inc("lane_log"); ctx.log(f"LANE bot{i} {pk[1]} {ln}" + (f" via ({via[0]:.0f},{via[1]:.0f})" if via else "") + f" | {info}")
        ctx.inc("obj_start"); ctx.log(f"bot{i} OBJ -> {pk[1]} {pk[0]:.0f} m (walking distance)") if ctx.stats["obj_start"] <= 150 else None
    if pl["state"] == "OBJ":
        ctx.inc(f"objpose_{b.get('pose')}")   # v41b: game pose while travelling (stuck hypothesis: prone crawl)
        lo = ctx.__dict__.setdefault("last_open", {}); kb = NAV._k(b["x"], b["z"])
        if kb is not None and not NAV.grid[kb] and not (getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b.get("y"))): lo[i] = kb   # v43c: last open cell of this bot; review s8t336 [handover1]: a swimmer's wet cell is no walk target (as the tick-wide writer)
        if CP_CLIMB_ON and (pl.get("climb") or _cp_climb_want(i, b, pl, now)):   # v59z200: a climb to the flag's floor under way goes on (before the upper-storey walk down, squad holds, the 2D field); v59z202: resumed / started early
            try:
                if _cp_climb(i, b, pl, now, early=not pl.get("climb")): return
            except Exception as e_:
                ctx.inc("cp_climb_exc"); pl.pop("climb", None); cp_climb_mem.pop(i, None); cp_climb_cool[(i, pl.get("cp"))] = now + CP_CLIMB_COOL_S
                if ctx.stats["cp_climb_exc"] <= 3: import traceback; ctx.log(f"CPCLIMB exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
        if pl.get("climbed") and NAV3D and nav3d.active(i, b, now): nav3d.leave(i, now, "climbed")   # v59z200: at the flag's floor - no walk down
        if pl.get("bld"):   # v49a (USER: buildings in the pathfinding): walking a through-building link with the building walker
            bl = pl["bld"]
            if bl.get("a") and not bl.get("in"):
                # v49m (USER screenshot t97c: bots clip on the pillar of an arched entrance; the walker approached the NEAREST node of the building,
                # often on the wall line beside the arch): first walk (street map) to the link's own doorway node, then the building walker
                ax_, ay_, az_ = bl["a"]
                if math.hypot(ax_ - b["x"], az_ - b["z"]) > BLD_DOOR_M and now - bl["t0"] < BLD_DOOR_S:
                    pl["target"] = (ax_, az_); pl.pop("wp2d_pts", None); mover.step(i, b, pl, now); ctx.inc("bld_door_ticks"); return
                bl["in"] = True
            r_ = bwalk(i, b, pl, now, bl["goal"])
            if r_ is None and now - bl["t0"] < bl["tmax"]: return
            res = "done" if r_ == "DONE" else "fail" if r_ == "FAIL" else "timeout"
            ctx.inc("bld_" + res); pl.pop("bld", None); pl.pop("bw", None)
            try: nav3d.leave(i, now, "bld")
            except Exception: pass
            if LINKOUT_ON and res == "done" and bl.get("cb") is not None:   # s8t490 LINKOUT
                ctx.__dict__.setdefault("last_open", {})[i] = NAV.link_side(bl["cb"], b["x"], b["z"]); NAV.__dict__.get("_wpc", {}).pop(i, None); ctx.inc("bld_linkout")
                if NAV.crossed(i, b["x"], b["z"], ctx.last_open[i]): ctx.inc("bld_linkside")   # s8t510 LINKSIDE (rule at nav.crossed)
            if bl.get("own"):   # s8t509 OWNFLOOR: says nothing about the passage itself
                ctx.inc("ofl_" + res)
                if res != "done" and own_floor is not None: own_floor.failed(bl["own"], now)
            elif res == "done":
                link_rec.setdefault(bl["li"], {"ok": -1e9, "bad": [], "off": None}).update(ok=now, bad=[])   # v59z220
                if bl.get("at") is not None: oneway.passed(NAV, bl["li"], bl["ca"], math.hypot(b["x"] - bl["at"][0], b["z"] - bl["at"][1]), now)   # s8t510 ONEWAY
            else:
                if bl.get("at") is not None and not getattr(ctx, "frozen", False): ctx.inc("oneway_shut", len(oneway.failed(NAV, bl["li"], bl["ca"], i, b["x"], b["z"], now, geostep.reach, ctx.log)))   # s8t510 ONEWAY
                link_failed(bl["li"], i, res, now)   # (was: bad for the run at once)
            if ctx.rn("bldlog") < 80: ctx.inc("bldlog"); ctx.log(f"BLD bot{i} link {bl['li']} {res} after {now - bl['t0']:.1f} s at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}){' up' if bl.get('up') else ''}")
            if pl.pop("bld_redo", None): release(i); ctx.plan.pop(i, None); ctx.inc("bld_redo")   # v59z220: re-tasked on the way - the new task now
            return
        if pl.get("uw") and _uw_step(i, b, pl, now): return   # s8t474 UNDERWAY: walking a passage under a deck
        if _underdeck_walk(i, b, now): return   # v59z91
        if NAV3D and hits.team.get(i) in (1, 2) and not _deck_route(i, b, pl, now) and not (i in resc and now - resc[i][3] <= 1.0) and nav3d.active(i, b, now):   # v47a: upper storey -> own-ray 3D navigation down; v59z90: not on a deck the 2D route follows; review s8t336 [gates1]: not while a building rescue drives the man (rule at nav3d.BLK_WALK)
            t3 = nav3d.step(i, b, pl, now, hits.team.get(i))
            if t3 == "GROUND": nav3d.leave(i, now, "ground")   # v47c: on terrain -> the 2D field takes over below
            else:
                if t3: pl["target"] = t3; mover.step(i, b, pl, now)
                else: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)
                return
        pl.pop("arrive_m", None); pl.pop("walk", None)
        if [pl.pop(k_, None) for k_ in ("mvnav", "wpnav", "wp_pts")][:2] != [None, None]: mv_stop(i)   # v47j: the 2D mover uses its own 1 m radius again after nav3d
        if pl.get("lane_retry") and now >= pl["lane_retry"] and not pl.get("via"):
            # v48z8: the lane was 'main' only because flank fields were pending (point fields are built in slices since v48z3) -> choose again
            ln, via, info = lanes.choose(i, b, pl["cp"], hits.team.get(i)); pl.pop("lane_retry", None)
            if ln == "main" and "pending" in info and now - pl["t0"] < LANE_RETRY_MAX_S: pl["lane_retry"] = now + LANE_RETRY_S; ctx.inc("lane_retry_wait")
            else:
                ctx.inc("lane_retry_" + ln); pl["lane"] = ln; lane_mem[i] = [pl["cp"], ln, via, now, False]
                if via:
                    pl["via"] = via; pl["via_path"] = lanes.paths.pop(i, None); pl["via_br"] = lanes.bridge.pop(i, None); pl["via_t"] = now + 10.0 + 0.6 * _plen(b, pl.get("via_path"), via)
                    pl["via_len0"] = _plen(b, pl.get("via_path"), via); pl["via_ang"] = lanes.meta.get(i, (0.0, 0.0))[1]; pl["lane_brg"] = lanes.meta.get(i, (None, 0))[0]; flank_meta[i] = (pl["cp"], pl["lane_brg"], pl["via_ang"], pl["via_len0"])   # v48z11
                    if ctx.stats.get("lane_log", 0) < 150: ctx.inc("lane_log"); ctx.log(f"LANE bot{i} {pl['cp']} {ln} via ({via[0]:.0f},{via[1]:.0f}) after retry | {info}")
        if commander is not None and commander.hold(i, b, pl, now):   # v59z38 loose squad cohesion: ahead of the leader / regroup before an assault
            ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); return
        es_ = crew.escort.get(i) if (CREW_ON and VEH_ON) else None
        if es_ and now - es_[2] < 3.0:   # v53k (US practice: infantry moves with the tanks and protects them from AT weapons): escort point beside / behind a moving tank
            de_ = math.hypot(es_[0] - b["x"], es_[1] - b["z"])
            if de_ < 3.0: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); ctx.inc("escort_hold"); return
            if NAV._clear(b["x"], b["z"], es_[0], es_[1]): pl["target"] = (es_[0], es_[1]); pl.pop("wp2d_pts", None); mover.step(i, b, pl, now); ctx.inc("escort_ticks"); return
            ctx.inc("escort_blocked")   # no straight line: the normal objective route (same direction) this tick
        if pl.get("via"):   # v45a flank lane: walk to the via point first
            vx, vz, vk = pl["via"]; dv = math.hypot(vx - b["x"], vz - b["z"])
            drop = "reached" if dv < VIA_REACH_M else "timeout" if now > pl["via_t"] else "blocked" if pl.get("blocked") else None
            if not drop and pl.get("via_path") is None and lanes_mod.WIDE:   # v48z9: kept lane / no path yet -> grid A* to the via
                # v53l (s7t7: 194 grid A* fallbacks = 2.5 ms/loop): first the cached coarse route to the via cell (nav.path_to, field shared by every bot
                # going there, sliced); grid A* only when that finds no route
                if not pl.get("via_br") and not pl.get("via_nobr"): pl["via_br"] = lanes.bridge_to(b, vk)   # s8t506 BRIDGELANE
                if pl.get("via_br") == "wait": pl["via_br"] = None; ctx.inc("lane_via_cwait"); ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return
                gk_ = pl["via_br"][1] if pl.get("via_br") else vk
                vs_ = pl.setdefault("via_st", {}); pr_ = NAV.path_to(vs_, b["x"], b["z"], gk_, now, HUNT_WP_M)
                if pr_ == "wait": ctx.inc("lane_via_cwait"); ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return
                pp_ = list(vs_["pp"]) if pr_ is not None and vs_.get("pp") else None
                if pp_: ctx.inc("lane_via_coarse")
                else: pp_ = NAV.astar_xz(b["x"], b["z"], NAV.x0 + gk_ % NAV.w + 0.5, NAV.z0 + gk_ // NAV.w + 0.5) if gk_ != vk else NAV.astar_xz(b["x"], b["z"], vx, vz); ctx.inc("lane_via_astar" if pp_ else "lane_via_noastar")
                pl["via_path"] = pp_ if pp_ else []
                if pp_: pl["via_t"] = max(pl["via_t"], now + 10.0 + 0.6 * _plen(b, pp_, pl["via"]))
            if not drop and LANEDRY_ON and pl.get("via_path") and lanes_mod.WIDE and _via_wet(i, b, pl, pl["via_path"], now): drop = "wet"   # s8t361 LANEDRY (rules at LANEDRY_ON)
            if not drop and pl.get("via_path") is not None and lanes_mod.WIDE:   # v48z9: follow the path to the wide via
                vp = pl["via_path"]
                legsight.pop(NAV, b["x"], b["z"], vp, HUNT_WP_M, pl, now)   # s8t493 LEGSIGHT (rules in legsight.py): a corner is passed when the next point is in sight
                # s8t369 review SPREADFIX PASS (USER 2026-12-08 Wake test 13:34). FACTS [V code]: the mover stops ARRIVE_M short of the shifted point, so
                # 'past the leg' (along >= 0) never came, and a slot +-2 man (20 m out) never got inside SPREAD_LAT_M + HUNT_WP_M 12 m - vp[0] stayed until
                # via_t. RULE [D] (switch spreadfix): window = his slot offset + HUNT_WP_M, the waypoint is passed within SPREAD_PASS_M of his shifted point
                # (pl sp_tg) or with his projection on the leg >= -SPREAD_PASS_M, the next point in clear sight. 0 = as before (no SPREADFIX at all).
                while SPREADFIX_ON and pl.get("lat") and len(vp) > 1 and math.hypot(vp[0][0] - b["x"], vp[0][1] - b["z"]) < SPREAD_LAT_M * abs(pl["lat"]) + HUNT_WP_M \
                        and ((pl.get("sp_tg") is not None and pl["sp_tg"][1] == (vp[0][0], vp[0][1]) and math.hypot(pl["sp_tg"][0][0] - b["x"], pl["sp_tg"][0][1] - b["z"]) < SPREAD_PASS_M)
                             or (b["x"] - vp[0][0]) * (vp[1][0] - vp[0][0]) + (b["z"] - vp[0][1]) * (vp[1][1] - vp[0][1]) >= -SPREAD_PASS_M * math.hypot(vp[1][0] - vp[0][0], vp[1][1] - vp[0][1])) \
                        and _leg_clear(b, vp):   # s8t369 SPREADFIX: in a side slot, at his shifted point or past it along the leg, the next point in clear sight (s8t473 SPREADPASS: the next leg's start)
                    vp.pop(0); ctx.inc("obj_spread_passed")
                if lanes_mod.last_done(b, pl.get("sp_tg"), vp, SPREAD_PASS_M): vp.pop(0); ctx.inc("lane_vialast")   # s8t490 VIALAST (rule in lanes.py)
                if vp and col_wait(i, b, pl, now): return
                if vp:   # v58t: the flank path legs get the lateral slot too (s7t42: v58s spread only the main / via-field legs, spacing unchanged)
                    kp_ = pl.get("sp_keep")   # s8t473 SPREADPASS: the shift chosen for this waypoint stays
                    if SPREADPASS_ON and kp_ is not None and kp_[1] == (vp[0][0], vp[0][1]) and now - kp_[2] < SPREAD_KEEP_S:
                        tsp_ = kp_[0]; ctx.inc("obj_spread_kept")
                        if tsp_ != kp_[1] and len(vp) > 1 and math.hypot(tsp_[0] - b["x"], tsp_[1] - b["z"]) < SPREAD_PASS_M + 0.5 and not _leg_clear(b, vp):   # at his shifted point, the next leg out of sight: the waypoint itself (the planner's leg starts there)
                            tsp_ = kp_[1]; pl["sp_keep"] = (tsp_, kp_[1], kp_[2]); ctx.inc("obj_spread_back")
                    else: tsp_ = (vp[0][0], vp[0][1]) if legsight.own(pl) else spread_wp(i, b, pl, vp[0], vp[1] if len(vp) > 1 else None); pl["sp_keep"] = (tsp_, (vp[0][0], vp[0][1]), now)
                    if pl.get("lsx") and tsp_ != (vp[0][0], vp[0][1]): tsp_ = (vp[0][0], vp[0][1]); pl["sp_keep"] = (tsp_, tsp_, now)   # s8t494 LSGEXACT: at a corner with the next leg out of sight the corner itself
                    ls_ = legsight.check(NAV, i, b, pl, tsp_, now, ctx.inc, _ls_log)   # s8t493 LEGSIGHT: that point still in a clear line from here?
                    if (ls_[0], ls_[1]) != (tsp_[0], tsp_[1]): tsp_ = (ls_[0], ls_[1]); pl["sp_keep"] = (tsp_, (vp[0][0], vp[0][1]), now)
                    pl["br"] = "vpath"
                    if tsp_ != (vp[0][0], vp[0][1]):
                        pl["target"] = tsp_; pl.pop("wp2d_pts", None)
                        if SPREADFIX_ON: pl["sp_tg"] = (tsp_, (vp[0][0], vp[0][1]))   # s8t369 review SPREADFIX PASS: his shifted point for this waypoint
                    else: pl["target"] = vp[0]; pl["wp2d_pts"] = vp[:6]
                    mover.step(i, b, pl, now); ctx.inc("lane_via_ticks"); return
                if pl.get("via_br"): _via_bridge(i, b, pl, now); return   # s8t506 BRIDGELANE
                drop = "reached"
            vf = lanes.via_field(pl["via"]) if not drop else None
            if not drop and vf is None: drop = "nofield"
            wv = NAV.waypoint_f(vf, None, b["x"], b["z"], hint=lo.get(i), ck=i) if not drop else None
            if not drop and wv is None: drop = "offfield"
            if not drop and LANEDRY_ON and _via_wet(i, b, pl, [(wv[0], wv[1])], now, "field"): drop = "wet"   # s8t361 LANEDRY: the via field's next leg too (own cache)
            if drop:
                ctx.inc("lane_via_" + drop); pl.pop("via", None); pl.pop("blocked", None)
                if i in lane_mem and lane_mem[i][0] == pl["cp"]: lane_mem[i][4] = True   # v45b: via done (any reason) -> main from here
                if drop != "reached" and ctx.stats["lane_via_" + drop] <= 40: ctx.log(f"LANEDROP bot{i} {pl['cp']} {pl.get('lane')} via ({vx:.0f},{vz:.0f}) {drop} at ({b['x']:.1f},{b['z']:.1f}), {dv:.0f} m from via")
            else:
                pl["target"] = spread_wp(i, b, pl, wv); pl["br"] = "vfield"; mover.step(i, b, pl, now); return   # v58s: lateral slot
        # v49o: team threat field (street stretches in sight of known enemies cost more -> buildings / cover); static field until it is built
        oi_ = _obj_info(i) if threat is not None else None   # v59z62f (USER s8t125: 'If they need to get somewhere quickly, then they can weight the risks and take
        urg_ = bool(oi_ and oi_["cp"] == pl["cp"] and oi_["ours"] and oi_["enemies_on"] > 0)   # more open routes'): our point with enemies on it = hurry -> the plain field
        if urg_: ctx.inc("threat_urgent_direct")
        if LR_ON and BLD_ROUTES and nav3d.pg is not None and not urg_ and hits.team.get(i) in (1, 2):   # v59z207 BUNKER ROUTE SPREAD (rules at LR_ON)
            lr_ = pl.get("lr")
            if lr_ is None or (lr_.get("done") and (now - lr_["t"] > LR_REDO_S or lr_.get("fid") != id(NAV.field.get(pl["cp"])))): _lr_pick(i, b, pl, now); lr_ = pl.get("lr")   # v59z209: the point's field rebuilt (a door / gate opened) -> choose again now
            if lr_ and not lr_.get("done") and lr_.get("li") is not None and _gate_lane(i, b, pl, now): return   # v59z218: its way to a passage goes through a gate
            if lr_ and not lr_.get("done") and _lr_walk(i, b, pl, now): return
        if _gate_lane(i, b, pl, now): return   # v59z218: a lane through a blown gate
        dry_ = drywalk.field(ctx, NAV, i, b, pl["cp"], now); w = NAV.waypoint_f(dry_, dry_, b["x"], b["z"], hint=lo.get(i), links=True, ck=i) if dry_ is not None else None   # s8t498 DRYWALK
        if w is None: w = threat.waypoint(perc._team(i), pl["cp"], b["x"], b["z"], hint=lo.get(i), ck=i) if (threat is not None and not urg_) else NAV.waypoint(pl["cp"], b["x"], b["z"], hint=lo.get(i), ck=i)   # v53f ck=i: waypoint reuse
        if w is not None and (pl.get("stage") or pl.get("rgw")): pl.pop("rgw", None); pl.pop("stage", None) and ctx.inc("stage_route")   # v59z209: a route again (the door / gate is gone) -> on to the point
        if w is None and NAV._k(b["x"], b["z"]) is not None and STG_ON and breach is not None and hits.team.get(i) in (1, 2) and cps.owned_by(pl["cp"]) != hits.team.get(i) \
                and commander is not None and commander.started_behind(hits.team.get(i)):   # only the map's attacker (sim: Axis men walked 214 m from commandpost to wait at the gate for the west bunker)
            try:   # v59z209 STAGE AT THE DOOR (rules at STG_ON): an attacker waits outside a standing enemy door / gate instead of another point
                if _stage_walk(i, b, pl, now): return
            except Exception as e_:
                pl.pop("stage", None); ctx.inc("stage_exc")
                if ctx.stats["stage_exc"] <= 3: import traceback; ctx.log(f"STAGE exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
        if w is None and NAV._k(b["x"], b["z"]) is not None and hasattr(NAV, "regridding") and NAV.regridding() and now - pl.get("rgw", now) < 30.0:
            pl.setdefault("rgw", now); ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); ctx.inc("obj_regrid_wait"); return   # v59z209: the fields are being rebuilt after a blast - wait here (by the door), not another point
        if w is None and NOWAY_STEP_R > 0 and NAV._k(b["x"], b["z"]) is not None and pl["cp"] in NAV.field and not (WAYOUT is not None and WAYOUT.way(b["x"], b["z"]) == "shut"):   # s8t441: no step through a fence
            # s8t418 STEP ONTO THE FIELD (Hastings 00:53: bot59 landed by parachute in 0.4 m of river water at (1830,1433), y 35.6 over terrain 34.56 under
            # the water level 35.0 - his cell and every cell within nav.OPEN_FAR_R 8 m had no route; the nearest cell WITH one lay 12 m north. 67 OBJNOWAY,
            # 70 s still; pocket.py skips men whose ground is under the water level): the nearest open cell within NOWAY_STEP_R m that has a route to
            # this point is the waypoint - next tick plans from there
            kk_ = NAV.open_fin(b["x"], b["z"], NAV.field[pl["cp"]], NOWAY_STEP_R)
            if kk_ is not None:
                wx_, wz_ = kk_ % NAV.w + NAV.x0 + 0.5, kk_ // NAV.w + NAV.z0 + 0.5
                w = (wx_, wz_, math.hypot(wx_ - b["x"], wz_ - b["z"]) + NAV.field[pl["cp"]][kk_] / 10.0); ctx.inc("obj_noway_step")   # (wx, wz, remaining m) as NAV.waypoint
                if now - ostep_t.get(i, -1e9) > 15.0 and len(ostep_t) < 200: ostep_t[i] = now; ctx.log(f"OBJSTEP bot{i} t{hits.team.get(i)} {pl['cp']}: no route from ({b['x']:.1f},{b['z']:.1f}) - steps {math.hypot(w[0] - b['x'], w[1] - b['z']):.0f} m to ({w[0]:.1f},{w[1]:.1f}), which has one")
        if w is None and NAV._k(b["x"], b["z"]) is not None:   # v59z203: on the walking map with no way to this point -> another point for OBJ_NOWAY_S
            obj_noway[(i, pl["cp"])] = now; ctx.inc("obj_noway")
            if ctx.stats["obj_noway"] <= 60 or ctx.stats["obj_noway"] % 200 == 0:
                ctx.log(f"OBJNOWAY bot{i} t{hits.team.get(i)} {pl['cp']} from ({b['x']:.1f},{b.get('y', 0.0):.1f},{b['z']:.1f}): no route on the walking map (a door / gate still shut?) - other points for {OBJ_NOWAY_S:.0f} s (#{ctx.stats['obj_noway']})")
            cp_ = pl["cp"]; release(i); ctx.plan.pop(i, None)
            if hits.team.get(i) in (1, 2) and cps.owned_by(cp_) == hits.team.get(i) and cp_ in NAV.cps and math.hypot(NAV.cps[cp_][0] - b["x"], NAV.cps[cp_][1] - b["z"]) < OBJ_NOWAY_HOLD_M:
                # a defender near its own point it has no way into (Axis on the bluff over the west bunker): holds where it stands (OBJHOLD, no slot) - not off to another point
                ctx.plan[i] = dict(state="OBJHOLD", cp=cp_, t0=now, target=None, why=f"no way into own point {cp_} - holds here"); ctx.inc("obj_noway_hold")
            return
        if w is None:
            # v59z178 (USER 2026-11-24 'Test done'. FACT [V 23:47-00:08 Mimoyecques log]: 23,083 'OBJ: position not on the nav map - dropped' lines -
            # bot19 at (651,816) 3 min 18 s, bot46 at (650,580) 4 min, both air-spawned in a C47 flying west of the walking-map box (x 700-1221) and
            # landed outside it; objective_pick still found them a point, so v59z90's _offmap_walk (called only when no point is found) never ran:
            # pick -> no waypoint -> drop, every loop): outside the box on dry ground -> the same straight walk in, the OBJ plan kept [D]
            ctx.inc("obj_offmap")
            if _offmap_walk(i, b, now): return
            if ctx.stats["obj_offmap"] <= 20 or ctx.stats["obj_offmap"] % 500 == 0: ctx.log(f"bot{i} OBJ: position ({b['x']:.1f},{b['z']:.1f}) not on the nav map - dropped (#{ctx.stats['obj_offmap']})")
            release(i); ctx.plan.pop(i, None); return
        # v59z65 (USER Tobruk test pic 3: '3 bots were stuck on the corner of a sandbag and bunker'). FACT [V Tobruk log 13:49:35-13:50:00]: bot13 / 16 /
        # 21, OBJ ALLIES_BASE_FIRSTLINE_right, all with the target (2072.5,609.2) 1.1-1.9 m away, 'pathmap blocked ahead 11111', stucks 1-3, 12 m from
        # the point (2084,612) - the route's last cells run into the bunker wall. Stuck twice within OBJ_STUCK_ARRIVE_M of the point = arrived [D]
        cxs_, czs_ = NAV.cps[pl["cp"]][0], NAV.cps[pl["cp"]][1]
        near_stuck_ = pl.get("stucks", 0) >= 2 and math.hypot(cxs_ - b["x"], czs_ - b["z"]) < OBJ_STUCK_ARRIVE_M
        if near_stuck_: ctx.inc("obj_arrive_stuck")
        # v59z96: a calm own point (no enemy known at it) is 'reached' OUT_ARRIVE_M before its capture radius - the holder's slot lies outside it
        arr_r_ = NAV.cps[pl["cp"]][2] - 3.0
        try:
            if HOLD_SLOTS and hits.team.get(i) in (1, 2) and holds.contested(pl["cp"], hits.team.get(i), now) is None: arr_r_ = NAV.cps[pl["cp"]][2] + _holdmod.OUT_ARRIVE_M; ctx.inc("obj_arrive_calm_chk")
        except Exception: pass
        if w[2] < arr_r_ or near_stuck_ or pl.get("climbed"):   # v59z200: a finished climb is an arrival (the top lies at the edge of the 2D radius)
            if CP_CLIMB_ON:   # v59z200: the flag stands a floor or more above the bot (a bunker top) -> up the building first
                try:
                    if _cp_climb(i, b, pl, now): return
                except Exception as e_:
                    ctx.inc("cp_climb_exc"); pl.pop("climb", None); cp_climb_mem.pop(i, None); cp_climb_cool[(i, pl.get("cp"))] = now + CP_CLIMB_COOL_S
                    if ctx.stats["cp_climb_exc"] <= 3: import traceback; ctx.log(f"CPCLIMB exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
            h0 = obj_hold.get(i)   # v41f (a26: 818 'arrivals' in 90 s - hold restarted every re-plan): resume a running hold at the same point
            start = h0[1] if h0 and h0[0] == pl["cp"] and now - h0[1] < OBJ_HOLD_S else now; obj_hold[i] = (pl["cp"], start)
            if start == now:   # v45a: arrival bearing from the point centre + lane (lane spread metric)
                ctx.inc("obj_arrived"); cx_, cz_, _ = NAV.cps[pl["cp"]]
                fm_ = flank_meta.get(i); lb_ = pl.get("lane_brg") if pl.get("lane_brg") is not None else (fm_[1] if fm_ and fm_[0] == pl["cp"] else lanes.meta.get(i, (None, 0))[0])
                if lb_ is not None:   # v48z11: where flankers really arrive - arrival bearing off the main route's bearing
                    off_ = abs((math.degrees(math.atan2(b["x"] - cx_, b["z"] - cz_)) - lb_ + 180.0) % 360.0 - 180.0)
                    ctx.inc(f"arr_{pl.get('lane', 'main')}_{'a30' if off_ < 30 else 'a60' if off_ < 60 else 'a120' if off_ < 120 else 'a180'}")
                ctx.log(f"bot{i} OBJ arrived at {pl['cp']} after {now - pl['t0']:.0f} s brg {math.degrees(math.atan2(b['x'] - cx_, b['z'] - cz_)):.0f} lane {pl.get('lane', '-')} team {hits.team.get(i)}") if ctx.stats["obj_arrived"] <= 300 else None
            cl_ = pl.get("climbed")
            ctx.plan[i] = dict(state="OBJHOLD", cp=pl["cp"], t0=start, target=None, why=f"holding {pl['cp']}")
            if cl_:   # v59z200: up at the flag's floor - hold right there (a ring slot is a 2D point: it would walk the bot back down)
                brg_ = None
                try: brg_ = holds.threat(pl["cp"], hits.team.get(i), now)[0]
                except Exception: brg_ = None
                ctx.plan[i].update(slot=(cl_[0], cl_[2]), at_slot=now, slot_t=now, brg=brg_, climbed=True, why=f"holding {pl['cp']} at the flag's floor")
                ctx.set_pose(i, "crouch"); ctx.send(f"ctl {i} 0 0 {CTL_MS}")
            elif HOLD_SLOTS: hold_enter(i, b, ctx.plan[i], now)
            else: ctx.send(f"ctl {i} 0 0 {CTL_MS}")
            return
        lf_ = pl.pop("lr_force", None)
        if lf_ is not None and now - lf_[3] < 2.0 and BLD_ROUTES and lf_[0] not in NAV.link_bad: NAV.wlink = lf_[:3]; ctx.inc("lr_force")   # v59z207: the chosen passage's link
        uwa_ = False
        if NAV.wlink and NAV.wlink[0] in (getattr(NAV, "under_li", None) or ()):   # s8t474 UNDERWAY: the route goes under a deck
            li_, ca_, cb_ = NAV.wlink; ax_, az_ = NAV.x0 + ca_ % NAV.w + 0.5, NAV.z0 + ca_ // NAV.w + 0.5
            if math.hypot(ax_ - b["x"], az_ - b["z"]) < UW_START_M:
                gx_, gz_ = NAV.x0 + cb_ % NAV.w + 0.5, NAV.z0 + cb_ // NAV.w + 0.5
                pl["uw"] = dict(li=li_, a=(ax_, az_), g=(gx_, gz_), t0=now, tmax=UW_T0_S + UW_S_PER_M * NAV.links[li_][2] / 10.0); ctx.inc("uw_start")
                if ctx.rn("uwlog") < 60: ctx.inc("uwlog"); ctx.log(f"UNDERWAY bot{i} {pl.get('cp')} takes passage {li_} under the deck ({ax_:.1f},{az_:.1f}) -> ({gx_:.1f},{gz_:.1f}) {NAV.links[li_][2] / 12.0:.0f} m")
                if _uw_step(i, b, pl, now): return
            else: uwa_ = True   # to its start cell itself (no side slot)
            NAV.wlink = None
        if NAV.wlink and BLD_ROUTES and nav3d.pg is not None:   # v49a: the route continues through a building from cell ca
            if _link_enter(i, b, pl, now, *NAV.wlink): return
        if col_wait(i, b, pl, now): return
        pl["target"] = (w[0], w[1]) if uwa_ else spread_wp(i, b, pl, w); pl["br"] = "uw_approach" if uwa_ else "main"   # v58s: lateral slot (was the route waypoint itself); s8t474 UNDERWAY: a passage's start itself
        mover.step(i, b, pl, now)
        if pl.get("blocked"):
            ctx.inc("obj_blocked"); ctx.log(f"bot{i} OBJ to {pl['cp']} blocked at ({b['x']:.1f},{b['z']:.1f}), waypoint ({w[0]:.1f},{w[1]:.1f}) - re-picked")
            obj_held[(i, pl["cp"])] = now; obj_blk[(i, pl["cp"])] = now; release(i); ctx.plan.pop(i, None)   # v59z38 obj_blk: squad pick skips it
        return
    if CP_AWARE and hits.team.get(i) in (1, 2) and not str(pl.get("dp_src") or "").startswith("ORDER") and cps.owned_by(pl["cp"]) == hits.team.get(i) and ctx.__dict__.get("obj_atk", {}).get(i, False) \
            and any(cps.owned_by(c) not in (None, hits.team.get(i)) for c in CAPTURABLE) and not _pspin.left_again(ctx, obj_held, i, pl["cp"], now):
        # v43a (user 23:11: bots idled ~8 s at a captured flag): the team owns the point now and another one is not ours -> move on
        ctx.inc("obj_left_captured"); ctx.log(f"bot{i} OBJHOLD {pl['cp']} owned by team {hits.team.get(i)} after {now - pl['t0']:.1f} s - next objective") if ctx.stats["obj_left_captured"] <= 60 else None
        obj_held[(i, pl["cp"])] = now; ctx.plan.pop(i, None); return
    if now - pl["t0"] > OBJ_HOLD_S and not pl.get("defpos"): obj_held[(i, pl["cp"])] = now; ctx.plan.pop(i, None); return   # v59z40: squad defenders stay (commander re-tasks / moves them)
    if slotstuck.check(ctx, holds, i, b, pl, now): hold_enter(i, b, pl, now); slotstuck.stay(ctx, i, b, pl, now); return   # s8t498 SLOTSTUCK
    if room_exit(i, b, now): return   # s8t494 ROOMEXIT
    if blocked_exit(i, b, now): return   # v49y: a holder standing in a blocked building cell leaves through a street door first
    if HOLD_SLOTS and pl.get("hold_retry") and hits.team.get(i) in (1, 2):
        pl.pop("hold_retry"); ctx.inc("hold_late_enter"); hold_enter(i, b, pl, now)
    if HOLD_SLOTS and pl.get("slot"): hold_step(i, b, pl, now); return
    hold_nn(i, b, pl, now)   # v44d: spacing metric for holders without a slot too (control runs)
    ctx.send(f"ctl {i} 0 0 {CTL_MS}")

# v53h (USER 2026-11-01: "When infantry are idle, they should resort to a crouched stance as opposed to standing"): idle = a brain-controlled soldier on
# foot with no plan or holding a point without a slot position (holders AT a slot already take the slot's pose, v44a/v48n), no target and no enemy
# seen in the last 1.5 s, that moved < IDLE_MOVE_M for IDLE_S -> crouch. It stands again when it leaves that state for a non-fight plan (fights set
# their own poses); any pose change by other code afterwards ends this pass's hold on the bot. [D] values.
IDLE_CROUCH, IDLE_S, IDLE_MOVE_M = True, 1.5, 0.6
IDLE_FIGHT_STATES = {"FIGHT", "MOVE", "FMOVE", "HOLD", "NOCOVER", "BREAK", "FSEARCH", "GREN", "HUNT", "VFIGHT", "VCOVER", "VEXP", "VHUNT", "GFLANK"}
idle_track, idle_crouched = {}, {}
WALK_STAND_STATES, walk_stand_t = ("BOARD",), {}   # v59z187: walkers that stand when no enemy is in sight (see idle_pose_pass)
def idle_pose_pass(now):
    wpz, pnd = ctx.__dict__.get("want_pose", {}), ctx.__dict__.get("pose_pending", {})
    for i, b in ctx.bots.items():
        if b["kind"] != 2 or not ab.controlled(i) or b.get("seated") == 1 or b.get("bseat") == 1 or b.get("veh") not in (None, "0x00000000", "0") or b.get("dying") == 1 or b.get("pose") == -1:
            idle_track.pop(i, None); idle_crouched.pop(i, None); continue
        pl = ctx.plan.get(i); st_ = pl.get("state") if pl else None
        tr = idle_track.get(i)
        if tr is None or math.hypot(b["x"] - tr[0], b["z"] - tr[1]) > IDLE_MOVE_M: idle_track[i] = tr = (b["x"], b["z"], now)
        sv_ = perc.seen.get(i); threat_ = b.get("t") is not None or (sv_ is not None and now - sv_[1] < 1.5)
        stk_ = _mv35.pushing(pl, now, ctx, i) or _mv35.gun_walker(globals().get("gunuse"), i)   # s8t490 STUCKSTAND: he pushes at a wall, he does not rest; s8t498 GUNSTAND
        idle = (st_ is None or (st_ == "OBJHOLD" and not pl.get("at_slot"))) and not threat_ and now - tr[2] >= IDLE_S and i not in ctx.pending and not stk_
        if i in idle_crouched:
            if (pnd.get(i) or ("crouch" if wpz.get(i, (None,))[0] == ctx.POSE_ID["crouch"] else "other")) != "crouch":   # other code asked for another pose since
                idle_crouched.pop(i); ctx.inc("idle_crouch_taken"); continue
            elig_ = st_ is None or (st_ == "OBJHOLD" and not pl.get("at_slot"))
            if now - tr[2] < IDLE_S or not elig_ or threat_ or stk_:
                idle_crouched.pop(i)
                # v59z187 (USER 2026-11-25 00:14 test: 'Bots sometimes crouch walk to get into vehicles at the main allied spawn despite there being no
                # enemy threat. They should be standing and running'. [V code]: a bot idle-crouched (no plan, waiting at the base) that got a BOARD plan
                # left this branch through 'not elig_' while it had not moved yet (now - tr[2] >= IDLE_S), so it was let go still crouched and walked
                # to the vehicle so - nothing else stands a BOARD walker up): a new plan that is not a fight stands it up too
                if (now - tr[2] < IDLE_S or not elig_ or stk_) and not threat_ and st_ not in IDLE_FIGHT_STATES and b.get("pose") == 1: ctx.set_pose(i, "stand"); ctx.inc("idle_crouch_stand")   # it walks again
            continue
        if st_ in WALK_STAND_STATES and b.get("pose") in (1, 2) and not threat_ and now - walk_stand_t.get(i, -1e9) > 1.5:
            # v59z187: a boarding / repairing walker crouched or prone with no enemy in sight (a pose left over from a fight, cover or idling) stands
            walk_stand_t[i] = now; ctx.set_pose(i, "stand"); ctx.inc("walk_stand_" + st_.lower())
            continue
        if idle and b.get("pose") == 0:
            if crew.naval is not None and crew.naval.on_ship(b): ctx.inc("idle_crouch_ship_skip"); continue   # v59i USER: ships are safe from ground fire - stand
            ctx.set_pose(i, "crouch"); idle_crouched[i] = now; ctx.inc("idle_crouch")

# v53l (USER 2026-11-01, after s7t7: all 6 repairs ended 'enemy seen' within 0.4 s - damaged vehicles are at the front): a REPAIR is abandoned only when
# the enemy in sight is within REPAIR_ENEMY_M or the engineer is in immediate danger (perception.danger: hit < 2 s / targeted / quick-killing shooter
# firing toward it); mines / disarming / medic walks keep the any-enemy-in-sight rule. [D]
REPAIR_ENEMY_M = 40.0
def repair_ok(i, b, near_m, now):
    if near_m is None or near_m < REPAIR_ENEMY_M: return False
    try: return not perc.danger(i, b, now, hits)
    except Exception: return False

HOLD_SLOTS = True     # v44a (user 12:31): spread out at the point, take cover from the expected threat direction, face it, crouch
FM_GAVEUP_M, FM_GAVEUP_S = 10.0, 60.0   # v59z78 [D]
SENTRY_ON, SENTRY_VIEW, SENTRY_EVERY_S, SENTRY_UP_S = _flag("holdsentry", True), 0.25, 10.0, 3.0   # v59z80 [D]
HOLD_WALK_S = 12.0    # design: give up walking to the slot after this long and hold where the bot stands
HOLD_ASTAR_MAX, HOLD_ASTAR_TICK = 40000, 6000   # [D] v59z53: hold-slot route search limit (s8t99: 27 m slot = 22,045 expansions) / expansions per brain tick for all bots (~15 ms)
hold_astar_bud = [0.0, 0]
# v59z101 UNREACHABLE HOLD SLOT / NO HOLDING IN THE WATER (USER Market Garden test 7: 'bots sometimes struggle to swim across rivers, or stall
# and go back and forth on the bank instead of crossing'; 'Jeeps still tend to sit idle at the base'). FACTS [V test 7 log, 21.3 min]: 79 hold
# slots had no walking route (hold_slot_unreach; A* 40000) and the bot 'holds where it stands' - the 30 logged ones were 54-407 m from their
# slot: bot57 / bot32 at the Allied base, 258-260 m from a slot; bot54 and bot56 SWIMMING at (1106.5,1075.3) / (1106.5,1010.8), slots 129 /
# 117 m off across the river - 7-10 s later 'SWIM bot54 ... no progress for 8 s while travelling -> land (1050.5,1019.5)', the bank they had
# come from (13 such exits; bot46 and bot49 twice). A squad position from a fire-and-movement bound, a player order or a siege is taken
# 'direct' from up to ORDER_DIRECT_M 400 m, a defence position from 80 m - farther than the slot search reaches, and across water. RULES [D]:
#   - a slot with no route more than HOLD_UNREACH_M away is given up: the bot's squad position is ignored for HOLD_UNREACH_S and it travels to
#     its point by the walking fields like any other soldier (then holds ON the point until the squad position is tried again);
#   - a swimmer never holds: OBJHOLD beyond the point's arrival distance while swimming becomes travel to the point, same HOLD_UNREACH_S.
HOLD_UNREACH_M, HOLD_UNREACH_S = 40.0, 40.0
hold_unreach = {}
def _def_pos(i, now):
    """commander.def_pos(i, now), or None while this bot's squad position is given up (hold_unreach)"""
    if commander is None: return None
    hu_ = hold_unreach.get(i)
    od_ = commander.order_for(i, now)   # v59z219: a player's order is given up for ORDER_RETRY_S only (a slot of THIS order it could not reach), not for 40 s
    if od_ is not None:
        o_ = (commander.__dict__.get("porder") or {}).get(i)
        if hu_ is not None and o_ is not None and hu_ >= o_["t0"] and now - hu_ < _cmdsup.ORDER_RETRY_S: ctx.inc("hold_unreach_order"); return None
        return od_
    if hu_ is not None:
        if now - hu_ < HOLD_UNREACH_S: ctx.inc("hold_unreach_nodefpos"); return None
        hold_unreach.pop(i, None)
    dp_ = commander.def_pos(i, now)
    hw_ = hold_wet.get(i)
    if dp_ is not None and hw_ is not None:
        if now - hw_[2] > HOLD_WET_S: hold_wet.pop(i, None)
        elif math.hypot(dp_[0] - hw_[0], dp_[1] - hw_[1]) <= HOLD_WET_M: ctx.inc("hold_wet_nodefpos"); return None
    return dp_
# v59z114 A POSITION ACROSS WATER IS NOT TRIED AGAIN (USER 2026-11-16, FH round 2: 'I noticed bots running in and out of the river banks back and
# forth'. FACTS [V log]: 80 SWIM lines in 16.5 min; the first 40 (the log limit) 'was holding for <point> ... in the water -> travels to the
# point, squad position ignored 40 s' - 28 for openbasecammo, 23 of them on the way to a VANTAGE position ('vantage 145 / 225 m from the
# point'), 14 to a fire-and-movement position; the same bots at the same river cells again and again: bot48 7x, bot35 6x, cells (280,480) 14x,
# (220,460) 13x, (260,480) 12x. The v59z101 rule sends the swimmer to its point for HOLD_UNREACH_S = 40 s; then the same position across the
# river is given again): the position that put this bot in the water is refused to it for HOLD_WET_S (within HOLD_WET_M) - it holds on its
# point instead; a position elsewhere is taken as before [D]
HOLD_WET_S, HOLD_WET_M = 300.0, 40.0
VF_INF_M, VF_INF_COOL_S = 25.0, 8.0   # [D] v59z116: see the VFIGHT branch of the main loop
# v59z171 (USER 'unaware' / player log: 8 of 51 player-hit bots were in VFIGHT, standing toward a vehicle; [V code] the fight with a vehicle ended only
# for an enemy soldier SEEN within VF_INF_M): a seen enemy soldier within VF_INF_HIT_M who hit this bot, or a teammate within
# perception.MATE_DANGER_M, in the last perception.DANGER_HIT_S ends it too - the man shooting at us comes first [D]
VF_INF_HIT_M = 80.0
def vf_shot_by(i, b, e, now):
    from brainlib.perception import MATE_DANGER_M as _mdm, DANGER_HIT_S as _dhs
    ti_ = hits.team.get(i); r2 = _mdm * _mdm
    for sh, tv, x, z, t, vi in perc._mate_hits(now):
        if sh == e and tv == ti_ and now - t < _dhs and (vi == i or (x - b["x"]) ** 2 + (z - b["z"]) ** 2 <= r2): return True
    return False
hold_wet = {}
# v59z200 CLIMB TO A RAISED POINT (USER 2026-11-28 Omaha Charlie test 3: 'Allied bots still don't seem to navigate up the bunkers after clearing the
# doors'). FACTS [V replay 155540 + log]: after DOORSTATE door 1 OPEN (15:58:07) 18 Allied soldiers went into the west bunker - all stayed at y 31.5-36
# (bot30 136 s), only the player went up (y 32 -> 43) and he took the point (t 254); the flag stands on the bunker top (west_bunker y 46.6, east 45.8 -
# cps.ypos), the walking fields seed the point from the 2D cells inside its 9 m radius - the front MG room at y 26-37 among them - so 'OBJ arrived
# at west_bunker' fired downstairs (16:00:41-45, 4 bots). The building graph (nav_bld, rebuilt s8t292) has the way up: door (949.5,31.0,1136.0) ->
# corridor z 1136 -> stairs (y 32 -> 35 -> 41) -> top (940.5,40.9,1143.5), 186 nodes (east bunker 212); the MG room is a piece of its own.
# RULE [D]: arriving at a point whose flag stands CP_CLIMB_DY or more above the bot, with a building-graph node within the radius 1-7 m under the
# flag that is a floor above the bot -> walk there (bwalk: street map to the building, then the building walker), CP_CLIMB_S at most, then hold
# AT that spot (no ring slot); no node / failed / timed out -> hold as before, no new try for CP_CLIMB_COOL_S.
CP_CLIMB_ON = _flag("cpclimb", True)
CP_CLIMB_DY, CP_CLIMB_S, CP_CLIMB_COOL_S = 5.0, 90.0, 90.0
# v59z202 CLIMB EARLY, KEEP IT, ENTER FROM THE FRONT (USER 2026-11-28 17:00 Omaha test, 3 screenshots of Allied bots on the slope / in the sandbag trench
# beside the east bunker: 'bots are still not using the bunkers to get up the cliff ... I did it, capped the point'). FACTS [V bf42brain.log + replay
# 20261128-170008, scratchpad climb2.py / doormap.py / rep_east.py]: the building graph is right (east door node (1072.5,30.5,1131.25) -> 205 nodes
# up the inside to the flag floor 39.7; the player walked exactly that at t 296-306); door 0 was blown OPEN at 17:03:03; but (1) the 2D point field
# of east_bunker reaches the flag through links 17-19 at (1072.5,1129.5) into a 448-node piece (y 26.5-33: the sandbag trench along the south wall,
# under the flag in 2D, NOT joined to the top) - bots 'arrived' there; (2) CPCLIMB started only on arrival (6 starts, 354 ticks, 0 DONE / FAIL /
# timeout lines): HUNT 'no spot within 16 m sees it' every ~6 s replaced the plan and dropped the climb, the next arrival started it afresh
# (bot51 3 starts 17:03:34-51 at the same spot); (3) bwalk took the door node at the doorway's south edge and walked straight at it from the
# south-east into the jamb ('OBJ to east_bunker blocked at (1075.4,1129.8)', stood 23 s; replay: two men 0.6 m from the door, none went in).
# RULES [D]: a bot in OBJ within CP_CLIMB_NEAR_M of a point whose flag stands CP_CLIMB_DY+ above it climbs at once (not on arrival) when the climb's
# street door is not a breach door still standing (that check also for the arrival climb); the climb survives other states for CP_CLIMB_RESUME_S
# (resumed when OBJ to the same point comes back, CP_CLIMB_S counts from its first start); a street door at a breach door is entered from the
# front: first a point CP_CLIMB_PORCH_M out along the door's normal, then straight through the door's centre
CP_CLIMB_NEAR_M, CP_CLIMB_RESUME_S, CP_CLIMB_DOOR_M, CP_CLIMB_PORCH_M, CP_CLIMB_EARLY_COOL_S, CP_CLIMB_HOLD_CHK_S = 45.0, 20.0, 3.0, 2.5, 8.0, 3.0
cp_climb_cool = {}; cp_climb_mem = {}; cp_climb_goal = {}
def _cp_goal(cp, cpy):
    """v59z202: the building-graph node 1-7 m under point cp's flag (cached per point) or None"""
    if cp not in cp_climb_goal:
        G = nav3d.pg; cx_, cz_, r_ = NAV.cps[cp]; goal = None
        for dy_ in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0):
            k_ = G.nearest(cx_, cpy - dy_, cz_, max(3.0, r_ - 1.0), 0.6)
            if k_ is not None: goal = G.p(k_); break
        cp_climb_goal[cp] = goal
    return cp_climb_goal[cp]
def _breach_door_at(x, z):
    """v59z202: (index, door dict) of the breach door within CP_CLIMB_DOOR_M of (x, z), or None"""
    if breach is None: return None
    for k_, d_ in enumerate(getattr(breach, "doors", None) or []):
        if math.hypot(d_["c"][0] - x, d_["c"][2] - z) < CP_CLIMB_DOOR_M: return k_, d_
    return None
def _porch_open(cx, cz, nx, nz, pm):
    """v59z202: the porch pm m out along a breach door's normal and the straight line from it to the door's centre stand on open 2D cells (the slab
    cells within 1.3 m of the centre do not count - the door's own)"""
    k_ = NAV._k(cx + nx * pm, cz + nz * pm)
    if k_ is None or NAV.grid[k_]: return False
    for q_ in range(0, 21):
        f_ = q_ / 20.0; x_ = cx + nx * pm * (1.0 - f_); z_ = cz + nz * pm * (1.0 - f_)
        if math.hypot(x_ - cx, z_ - cz) <= 1.3: break
        k_ = NAV._k(x_, z_)
        if k_ is None or NAV.grid[k_]: return False
    return True
def _climb_door(goal, b):
    """v59z202: the street door a climb to goal takes from where bot b stands -> ((x, z), None) or (None, why not)"""
    gk_ = nav3d._pre_goal(goal)[0]
    if gk_ is None: return None, "no goal node"
    dr_ = spots_mod.door_for(holds.spots, nav3d.pg, gk_, b["x"], b["z"]) if holds.spots is not None else None
    if dr_ is None: return None, "no street door"
    bd_ = _breach_door_at(dr_[1], dr_[3])
    if bd_ is not None and breach.standing(bd_[0]): return None, f"its door {bd_[0]} {bd_[1]['tpl']} still stands"
    return (dr_[1], dr_[3]), None
def _cp_climb_want(i, b, pl, now):
    """v59z202: resume a climb dropped by another state, or start one early (within CP_CLIMB_NEAR_M of a raised flag) -> True = run _cp_climb"""
    cp = pl.get("cp"); m_ = cp_climb_mem.get(i)
    if m_ is not None:
        if m_["cp"] == cp and m_.get("sol") == b.get("sol") and now - m_["seen"] < CP_CLIMB_RESUME_S and now - m_["t0"] < CP_CLIMB_S:
            pl["climb"] = m_; pl.pop("bw", None); ctx.inc("cp_climb_resume"); return True
        cp_climb_mem.pop(i, None)
        if now - m_["t0"] >= CP_CLIMB_S: cp_climb_cool[(i, m_["cp"])] = now + CP_CLIMB_COOL_S; ctx.inc("cp_climb_timeout_away")   # its time ran out while away: as a timeout
    if cp is None or pl.get("climbed") or b.get("y") is None or nav3d.pg is None or cp not in NAV.cps or now < cp_climb_cool.get((i, cp), 0.0): return False
    cpy = (getattr(cps, "ypos", {}) or {}).get(cp)
    if cpy is None or cpy - b["y"] < CP_CLIMB_DY: return False
    return math.hypot(NAV.cps[cp][0] - b["x"], NAV.cps[cp][1] - b["z"]) < CP_CLIMB_NEAR_M
def _cp_climb(i, b, pl, now, early=False):
    """-> True while the bot climbs to the flag's floor (this tick used), False = arrive as before (pl['climbed'] = goal after a climb)"""
    cp = pl["cp"]; cpy = (getattr(cps, "ypos", {}) or {}).get(cp)
    if cpy is None or b.get("y") is None or nav3d.pg is None or cp not in NAV.cps: return False
    st = pl.get("climb")
    if st is None:
        if pl.get("climbed") or cpy - b["y"] < CP_CLIMB_DY or now < cp_climb_cool.get((i, cp), 0.0): return False
        goal = _cp_goal(cp, cpy)
        fl_ = b["y"] - nav3d_mod.FOOT_UP
        if goal is None or goal[1] - fl_ < CP_CLIMB_DY - 2.0:
            cp_climb_cool[(i, cp)] = now + CP_CLIMB_COOL_S; ctx.inc("cp_climb_nonode" if goal is None else "cp_climb_level")
            if not early and ctx.stats.get("cp_climb_log", 0) < 60: ctx.inc("cp_climb_log"); ctx.log(f"CPCLIMB bot{i} {cp}: flag y {cpy:.1f}, bot floor {fl_:.1f} - {'no building node under the flag' if goal is None else 'its floor %.1f is not above the bot' % goal[1]} - holds here")
            return False
        dxz_, why_ = _climb_door(goal, b)   # v59z202: never at a breach door still standing; an early climb needs a street door
        if dxz_ is None and (early or why_.startswith("its door")):
            cp_climb_cool[(i, cp)] = now + CP_CLIMB_EARLY_COOL_S; ctx.inc("cp_climb_nodoor_early" if early else "cp_climb_door_shut")
            if not early and ctx.stats.get("cp_climb_log", 0) < 60: ctx.inc("cp_climb_log"); ctx.log(f"CPCLIMB bot{i} {cp}: flag y {cpy:.1f} is {cpy - b['y']:.1f} m above - {why_} - holds here")
            return False
        pl["climb"] = st = dict(goal=goal, t0=now, cp=cp, sol=b.get("sol"), seen=now, early=early); pl.pop("bw", None); ctx.inc("cp_climb_start" + ("_early" if early else ""))
        cp_climb_mem[i] = st
        if ctx.stats.get("cp_climb_log", 0) < 60: ctx.inc("cp_climb_log"); ctx.log(f"CPCLIMB bot{i} {cp}: flag y {cpy:.1f} is {cpy - b['y']:.1f} m above the bot at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}){' %.0f m from the point' % math.hypot(NAV.cps[cp][0] - b['x'], NAV.cps[cp][1] - b['z']) if early else ''} -> climbs to ({goal[0]:.1f},{goal[1]:.1f},{goal[2]:.1f}) by the door at ({dxz_[0]:.1f},{dxz_[1]:.1f})" if dxz_ else f"CPCLIMB bot{i} {cp}: climbs to ({goal[0]:.1f},{goal[1]:.1f},{goal[2]:.1f}) ({why_})")
    st["seen"] = now
    r_ = bwalk(i, b, pl, now, st["goal"])
    if r_ is None and now - st["t0"] < CP_CLIMB_S: ctx.inc("cp_climb_ticks"); return True
    res = "DONE" if r_ == "DONE" else ("FAIL" if r_ == "FAIL" else "timeout")
    pl.pop("climb", None); pl.pop("bw", None); cp_climb_mem.pop(i, None); ctx.inc("cp_climb_" + res.lower())
    try: nav3d.leave(i, now, "climb")
    except Exception: pass
    if res == "DONE": pl["climbed"] = st["goal"]
    else: cp_climb_cool[(i, cp)] = now + CP_CLIMB_COOL_S
    if ctx.stats.get("cp_climb_log", 0) < 60: ctx.inc("cp_climb_log"); ctx.log(f"CPCLIMB bot{i} {cp}: {res} after {now - st['t0']:.0f} s at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}){' - holds here' if res == 'DONE' else ' - holds where it is'}")
    return False

def hold_enter(i, b, pl, now):
    team = hits.team.get(i)
    dp_ = _def_pos(i, now)   # v59z40: squad defence position toward the threat (commander.def_anchor)
    if dp_ is not None and team in (1, 2) and not str(dp_[4]).startswith("ORDER") and holds.flag_call(i, b, pl["cp"], team, now):   # s8t506 FLAGFIRST (rule at brainlib/hold.py)
        dp_ = None; pl.pop("defpos", None); ctx.inc("hold_flagfirst")
        if ctx.rn("hold_flagfirst") <= 60: ctx.log(f"FLAGFIRST bot{i} t{team}: an enemy at own point {pl['cp']} - to the flag, not to the squad's position, {math.hypot(NAV.cps[pl['cp']][0] - b['x'], NAV.cps[pl['cp']][1] - b['z']):.0f} m")
    if dp_ is not None: pl["defpos"] = (dp_[0], dp_[1]); pl["dp_src"] = str(dp_[4]); ctx.inc("hold_defpos")
    elif commander is not None and team in (1, 2):   # v59z48: why a squad defender holds ON the point (s8t91: 7 BUNKERS holders clustered after an air raid, reason not logged)
        w_ = (getattr(commander, "dp_why", {}) or {}).get(i, "attack / no position"); ctx.inc("hold_nodefpos_" + w_.replace(" ", "_").replace("/", ""))
        if ctx.stats.get("defposnone_log", 0) < 60: ctx.inc("defposnone_log"); ctx.log(f"DEFPOSNONE bot{i} t{team} holds ON {pl['cp']}: {w_}")
    _R = _tacmod.FM_SLOT_R if (dp_ is not None and str(dp_[4]).startswith(("FM", "ORDER"))) else (_cmdmod.DEF_SLOT_R if commander is not None else 0.0)   # v59z47: fire teams stay compact
    r = holds.assign(i, b, pl["cp"], team, now, center=(dp_ + (_R,)) if dp_ is not None else None) if team in (1, 2) else None
    if not r and dp_ is not None and str(dp_[4]).startswith("ORDER") and NAV is not None:   # v59z219: no free slot by the player -> an open cell near him
        for q_ in range(8):
            a_ = math.radians(45.0 * ((i + q_) % 8)); ox_, oz_ = dp_[0] + (3.0 + q_ % 3) * math.sin(a_), dp_[1] + (3.0 + q_ % 3) * math.cos(a_); k_ = NAV._k(ox_, oz_)
            if k_ is not None and not NAV.grid[k_] and not (NAV.water is not None and NAV.water[k_] and k_ not in NAV.deck): r = (ox_, oz_, None, dp_[3], "order", None); ctx.inc("hold_order_slot"); break
        if not r: hold_unreach[i] = now; ctx.inc("hold_order_noslot"); release(i); ctx.plan.pop(i, None); return   # he goes on to his objective (and turns back once there is room by the player)
    if not r:
        # v44b: log the hold_noslot cause (team not 1/2, or every ring candidate rejected - counts per filter)
        ctx.inc("hold_noslot"); ctx.inc("hold_noslot_team" if team not in (1, 2) else "hold_noslot_full")
        if team not in (1, 2): pl["hold_retry"] = True   # v44c (hb1: all 9 noslot = team None, hits.team peek refreshes every 3 s) -> retry once known
        if ctx.rn("hold_noslot") <= 60:
            ctx.log(f"HOLDNOSLOT bot{i} {pl['cp']} team {team} pos ({b['x']:.1f},{b['z']:.1f}) why {getattr(holds, 'why', None) if team in (1, 2) else '-'}")
        ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return
    x, z, cov, brg, src, s3 = r; pl["slot"] = (x, z); pl["brg"] = brg; pl["slot_t"] = now
    pl["slot_calm"] = bool(holds.calm.get(i)); ctx.inc("hold_slot_calm" if pl["slot_calm"] else "hold_slot_contested")   # v59z96: picked for a calm own point (outside the radius) or not
    pl["slot_view"] = None if s3 else (holds.__dict__.get("view") or {}).get(i); pl.pop("sentry_up", None)   # v59z80: share of the approach a standing eye sees from the slot (hold._view)
    pl["slot_walk_s"] = max(HOLD_WALK_S, math.hypot(x - b["x"], z - b["z"]) / 2.5 + 10.0)   # v59z40: a far defence slot gets its walking time
    pl.pop("slot3", None); pl.pop("bw", None); pl.pop("at_slot", None); pl.pop("confirm_t", None)
    for k_ in ("slot_path", "slot_direct", "slot_job", "wp2d_pts"): pl.pop(k_, None)   # v59z53 (s8t99): a new slot gets its own route (the old slot's path / 'direct' flag was reused)
    if s3:   # v48n: building window spot (floor y, pose, spot index)
        pl["slot3"] = s3; ctx.inc("hold_spot")
        if ctx.rn("hold_spot") <= 120: ctx.log(f"HOLDSPOT bot{i} {pl['cp']} spot {s3[2]} ({x:.2f},{s3[0]:.2f},{z:.2f}) {s3[1]}, threat {brg:.0f} deg ({src}), bot at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f})")
    oth = [math.hypot(v[1] - x, v[2] - z) for j, v in holds.live(pl["cp"]) if j != i]
    ctx.inc("hold_assign"); ctx.inc("hold_cover" if cov else "hold_open"); ctx.inc("hold_brg_" + (src.split()[0] if src else "none"))
    if str(src or "").startswith("expected approach") and ctx.stats.get("defc_hold_log", 0) < 150:   # v59z226: HOLD lines stop after 120 assigns
        ctx.inc("defc_hold_log"); ctx.log(f"DEFCHOLD bot{i} {pl['cp']} {'spot %d %s' % (s3[2], s3[1]) if s3 else 'slot'} ({x:.1f},{z:.1f}) {math.hypot(x - b['x'], z - b['z']):.0f} m away, {math.hypot(x - NAV.cps[pl['cp']][0], z - NAV.cps[pl['cp']][1]):.0f} m from the flag, faces {brg:.0f} deg = {src}, cover {'%.1f m' % cov if cov else 'none'}")
    if ctx.rn("hold_assign") <= 120:
        ctx.log(f"HOLD bot{i} {pl['cp']} slot ({x:.1f},{z:.1f}) {math.hypot(x - b['x'], z - b['z']):.1f} m away, cover "
                f"{'%.1f m' % cov if cov else 'none'}, threat {'%.0f' % brg if brg is not None else '-'} deg ({src}), nearest holder "
                f"{'%.1f m' % min(oth) if oth else '-'}, {'calm point: %.0f m from the flag (radius %.0f)' % (math.hypot(x - NAV.cps[pl['cp']][0], z - NAV.cps[pl['cp']][1]), NAV.cps[pl['cp']][2]) if pl['slot_calm'] else 'contested / not ours'}")

def bwalk(i, b, pl, now, goal):
    """v48n: walk to a building goal (x, floor y, z): 2D field to the open cell nearest the goal until the bot stands on the goal's map piece
    (or within 2.5 m of that cell), then nav3d PRE goal mode - the goto3d test route (v48d). -> 'DONE' / 'FAIL' / None (moving)"""
    st = pl.setdefault("bw", {"phase": "2d"})
    if nav3d.pg is None: return "FAIL"
    if room_exit(i, b, now): return None   # s8t494 ROOMEXIT
    if st["phase"] == "2d":
        gk_, piece_ = nav3d._pre_goal(goal)
        if gk_ is None: ctx.inc("bwalk_fail_goal"); return "FAIL"
        if "k" not in st:
            # v49r (t97i bot9: walked to the open cell nearest the window (516,356) - the building's back wall, its doors at (520-522,361-363) 6-7 m
            # away -> no building node within BW_NEAR_M -> FAIL 'noroute'): walk to a STREET DOOR of the window's building first
            dr_ = spots_mod.door_for(holds.spots, nav3d.pg, gk_, b["x"], b["z"]) if holds.spots is not None else None
            dk_ = _door_k(dr_) if dr_ is not None else None   # s8t489: None = no open cell at that door (TypeError below, the rest of the step lost) -> the open cell nearest the goal
            if dr_ is not None and dk_ is None: ctx.inc("bwalk_door_none")
            if dk_ is not None: st["k"] = dk_; st["door"] = (dr_[1], dr_[3]); ctx.inc("bwalk_door")
            else:
                for r_ in range(0, 16):
                    k_ = NAV.open_k(goal[0], goal[2], r_)
                    if k_ is not None: st["k"] = k_; break
                else: return "FAIL"
        ax_, az_ = NAV.x0 + st["k"] % NAV.w + 0.5, NAV.z0 + st["k"] // NAV.w + 0.5
        # v59z223 (rules at nav3d GROUND_AGL; was: any node of the piece within 1.0 m / 1.2 m of height, the other side of a wall included): on a node, or
        # a node within 1 m in an open cell the walking map sees from here
        on_piece = nav3d.on_map(b, piece_) is not None
        if not on_piece:
            kn_ = nav3d.on_map(b, piece_, 1.0); kb_ = NAV._k(b["x"], b["z"]) if kn_ is not None else None
            if kb_ is not None and not NAV.grid[kb_]:
                q_ = nav3d.pg.p(kn_); kq_ = NAV._k(q_[0], q_[2]); on_piece = kq_ is not None and not NAV.grid[kq_] and NAV._los(kb_, kq_)
        at_door = "door" in st and math.hypot(st["door"][0] - b["x"], st["door"][1] - b["z"]) < BW_DOOR_M
        again_ = now - st.get("wall_t", -1e9) > BW_WALL_S   # v59z223: turned back at a wall: on along the walking map for BW_WALL_S first
        end_ = math.hypot(ax_ - b["x"], az_ - b["z"]) < (0.8 if "door" in st else 2.5)   # v59z223: ... with a door: its open cell reached (the street walk has nowhere further to go, 1.3 m short of two doors)
        if on_piece or (again_ and (at_door or end_)): st["phase"] = "3d"; ctx.inc("bwalk_3d")
        else:
            # v59z202 ENTER FROM THE FRONT (rules at CP_CLIMB_NEAR_M): a street door at a breach door -> first the point CP_CLIMB_PORCH_M out along the
            # door's normal (unless the bot already stands in front of the opening), then straight through the door's centre
            if "door" in st and "porch" not in st:
                bd_ = _breach_door_at(st["door"][0], st["door"][1]); st["porch"] = None
                if bd_ is not None:   # the porch: the farthest of CP_CLIMB_PORCH_M / 2 / 1.5 / 1.2 m out whose straight line to the door is open (west bunker: a wall 2.5 m out)
                    d_ = bd_[1]
                    for pm_ in (CP_CLIMB_PORCH_M, 2.0, 1.5, 1.2):
                        if _porch_open(d_["c"][0], d_["c"][2], d_["n"][0], d_["n"][1], pm_):
                            st["porch"] = (d_["c"][0], d_["c"][2], d_["n"][0], d_["n"][1], d_["w"][0], d_["w"][1], d_.get("hw", 1.0), pm_); break
                    if st["porch"] is None: ctx.inc("bwalk_porch_none")
            po_ = st.get("porch")
            if po_ is not None and "porch_t0" not in st:
                st["porch_t0"] = now
                if (b["x"] - po_[0]) * po_[2] + (b["z"] - po_[1]) * po_[3] < -0.5: st["porch_ph"] = 2   # already behind the door plane (inside): no porch
            if po_ is not None and st.get("porch_ph", 0) < 2 and now - st["porch_t0"] < 15.0:
                cx_, cz_, nx_, nz_, wx_, wz_, hw_, pm_ = po_
                al_ = (b["x"] - cx_) * nx_ + (b["z"] - cz_) * nz_; la_ = (b["x"] - cx_) * wx_ + (b["z"] - cz_) * wz_
                px_, pz_ = cx_ + nx_ * pm_, cz_ + nz_ * pm_
                if st.get("porch_ph", 0) == 0 and (math.hypot(px_ - b["x"], pz_ - b["z"]) < 0.8 or (0.3 < al_ < pm_ + 1.0 and abs(la_) < hw_ * 0.6)):
                    st["porch_ph"] = 1; ctx.inc("bwalk_porch_front")
                pl.pop("arrive_m", None); pl.pop("walk", None)
                if [pl.pop(k2, None) for k2 in ("mvnav", "wpnav", "wp_pts")][:2] != [None, None]: mv_stop(i)
                if st.get("porch_ph", 0) == 0:
                    pk_ = NAV.open_k(px_, pz_, 1)
                    pr_ = NAV.path_to(st, b["x"], b["z"], pk_, now, HUNT_WP_M) if pk_ is not None else None
                    if pr_ == "wait": ctx.send(f"ctl {i} 0 0 {CTL_MS}"); ctx.inc("bwalk_path_wait"); return None
                    if pr_ is not None: w = pr_[0]; pl["wp2d_pts"] = pr_[1]
                    else: w = (px_, pz_); pl.pop("wp2d_pts", None)
                    pl["target"] = (w[0], w[1]); mover.step(i, b, pl, now); ctx.inc("bwalk_porch"); return None
                if al_ > -1.0:   # in front of the opening / in the doorway: straight through its centre (the walker takes over at the door node, BW_DOOR_M)
                    pl.pop("wp2d_pts", None); pl["target"] = (cx_ - nx_ * 1.0, cz_ - nz_ * 1.0); mover.step(i, b, pl, now); ctx.inc("bwalk_porch_in"); return None
                st["porch_ph"] = 2
            pr_ = NAV.path_to(st, b["x"], b["z"], st["k"], now, HUNT_WP_M)   # v53h: coarse-field path (was a 1 m point field per door: 5.5 ms/loop in s7t4)
            if pr_ == "wait": ctx.send(f"ctl {i} 0 0 {CTL_MS}"); ctx.inc("bwalk_path_wait"); return None
            if pr_ is not None: w = pr_[0]; pl["wp2d_pts"] = pr_[1]; ctx.inc("bwalk_path")
            elif room_exit(i, b, now, True): st.pop("pk", None); st.pop("pp", None); return None   # s8t494 ROOMEXIT: no way out of this room on the ground map
            else:
                aw_ = apartway.apart(NAV, st["k"], b["x"], b["z"])   # s8t510 APARTWAY
                if aw_ is None: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); ctx.inc("bwalk_path_wait"); return None
                if aw_: st["apart"] = True; ctx.inc("bwalk_apart"); ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); return "FAIL"
                ow_ = _ow509.step(NAV, st, b["x"], b["z"], goal, now, ctx)   # s8t509 OTHERWAY (rule in brainlib/otherway.py)
                if ow_ is not None:
                    ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)
                    return None if ow_ == "again" else "FAIL"
                pl.pop("wp2d_pts", None); f = NAV.point_field(st["k"]); w = NAV.waypoint_f(f, None, b["x"], b["z"], ck=i) if f is not None else None; ctx.inc("bwalk_field")
            if w is None: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return None
            pl.pop("arrive_m", None); pl.pop("walk", None)
            if [pl.pop(k2, None) for k2 in ("mvnav", "wpnav", "wp_pts")][:2] != [None, None]: mv_stop(i)
            pl["target"] = (w[0], w[1]); mover.step(i, b, pl, now); return None
    r = nav3d.step(i, b, pl, now, hits.team.get(i), goal=goal)
    if r == "DONE": ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); return "DONE"
    if r is None and now - (nav3d.st.get(i) or {}).get("noplan_t", -1e9) < 0.5: ctx.inc("bwalk_fail_noplan"); ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); return "FAIL"   # v48z12; v49r counter
    if r is None and now - (nav3d.st.get(i) or {}).get("walled_t", -1e9) < 0.5:
        # v59z223: building nodes near, all behind a wall / ledge - he stands outside: along the walking map to the door again (BW_WALL_N
        # times, BW_WALL_S each), else (no open cell by him) -> FAIL; never straight at the wall (bwalk_approach below)
        st["walled"] = st.get("walled", 0) + 1; ctx.inc("bwalk_walled"); gc_ = NAV.open_k(b["x"], b["z"], 1); nav3d.leave(i, now, "walled")
        if gc_ is not None and st["walled"] <= BW_WALL_N:
            st["phase"] = "2d"; st["wall_t"] = now
            for k2 in ("k", "door", "porch", "porch_t0", "porch_ph"): st.pop(k2, None)
            ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return None
        ctx.inc("bwalk_fail_walled"); ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); return "FAIL"
    if r is None and now - (nav3d.st.get(i) or {}).get("nostart_t", -1e9) < 0.5:
        # v49c (t96t: n3d_pre_nostart 18725, bld 19 timeouts - the bot stood at the link's 2D cell, > 1.5 m from every building node): walk to the
        # nearest node of the goal's piece within BW_NEAR_M (street map), then the building walker starts from it; none -> FAIL
        gk2, piece2 = nav3d._pre_goal(goal)
        nk = nav3d.pg.nearest(b["x"], b["y"] - nav3d_mod.FOOT_UP, b["z"], BW_NEAR_M, 2.0, allow=piece2) if piece2 else None
        if nk is None: ctx.inc("bwalk_nonode"); ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); return "FAIL"
        q_ = nav3d.pg.p(nk); pl["target"] = (q_[0], q_[2]); pl.pop("arrive_m", None); mover.step(i, b, pl, now); ctx.inc("bwalk_approach"); return None
    if r: pl["target"] = r; mover.step(i, b, pl, now)
    else: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)
    return None

# s8t332 (USER 2026-12-02 FH Iwo 21:21: 'The axis couldn't figure out how to get into the Type 92 MG positions - I got into both'). FACTS [V replay
# + nav_bld]: gun 9's entry (935.9,78.8,975.3) sits on a mound; the old pick tried floor = entry y - 1.0 first and took a terrain node at the mound's
# foot (936.0,77.82,975.75) 2.02 m from the entry, before the 12 mound-top nodes 0.0-0.5 m away (floor +1.03..1.20); bots waited there 2.6-2.7 m 3D
# out until the timeout. Now: every node in both old windows (floor y-2.2 .. y+1.2, the 1.5 m cell square) is scored by the 3D distance from its standing
# point (floor + FOOT_UP) to the entry, the old score (2D + 2 x height) breaks ties [D]
GUN_BNODE_R = 1.5
GUNSPOT_ON, GUNSPOT_M = _flag("gunspot", True), 1.6   # s8t441, switch gunspot (rule in _gun_goal)
def _gun_goal(G, x, y, z):
    """-> the building-map node a man standing on comes nearest the gun entry (x, y, z) from, or None"""
    fu = nav3d_mod.FOOT_UP; r = int(math.ceil(GUN_BNODE_R / G.g)); i0, j0 = round(x / G.g), round(z / G.g); best = None
    # s8t441 GUNSPOT (USER Essen 2026-12-13: 'Three bots couldn't reach one bunker gun near the Wasserfall ... make sure the fixes apply to all future map
    # generations'). FACTS [V nav_bld.bin of 26 maps]: the node nearest that gun's entry lies in a sealed piece (928 nodes, no way in) inside the bunker, the place a
    # man gets to is an alcove 1.4 m from the entry; 14 map guns on 7 maps (Iwo_Jima 2, Tobruk 2, Broodseinde 5 ..) had their goal in a sealed room. RULE [D]: a
    # node a man can get to within GUNSPOT_M of the entry wins over a nearer sealed one. Asked of the map data itself, so it holds for every map built later
    lv_ = G.live() if GUNSPOT_ON else None; bl_ = None
    for di in range(-r, r + 1):
        for dj in range(-r, r + 1):
            for k in G.cell.get((i0 + di, j0 + dj), ()):
                px, py, pz = G.p(k)
                if py < y - 2.2 or py > y + 1.2: continue
                h = math.hypot(px - x, pz - z)   # (the old nearest() window: the whole cell square, corners to ~2.1 m)
                sc = (round(math.sqrt(h * h + (py + fu - y) ** 2), 2), h + 2 * min(abs(py - (y - 1.0)), abs(py - y)))
                if best is None or sc < best[0]: best = (sc, k)
                if lv_ is not None and lv_[k] and sc[0] <= GUNSPOT_M and (bl_ is None or sc < bl_[0]): bl_ = (sc, k)
    if bl_ is not None and not lv_[best[1]]: ctx.inc("gunspot_live"); return bl_[1]
    return best[1] if best else None
def _gun_bnode(x, y, z):   # v59z81 (gunuse): the building-map node at a gun's entry point (the entry's height is the floor or ~1 m above it) -> (x, floor y, z) or None
    G = getattr(nav3d, "pg", None)
    if G is None: return None
    k = _gun_goal(G, x, y, z)
    return G.p(k) if k is not None else None
gunuse.bwalk = bwalk; gunuse.bnode = _gun_bnode
def _bnode_live(nd):   # s8t441: can a man get to this building node from the street?
    G = getattr(nav3d, "pg", None); k = G.nearest(nd[0], nd[1], nd[2], 0.2, 0.2) if G is not None else None
    return k is not None and bool(G.live()[k])
gunuse.bnode_live = _bnode_live
gunuse.leave3d = lambda j, t, why: nav3d.leave(j, t, why) if j in nav3d.st else None   # s8t342 review: a gun walk given up inside ends its nav3d session
gunuse.n3dwait = lambda j: j in nav3d.mkway or (j in nav3d.waiting and not nav3d.waiting[j][2])   # s8t342 review: stair yield / make-way - no GWSTILL stall
# v59z208 (gunuse STOREY_DY): the building-map walk from a bot to a gun's entry on another floor - A* on nav_bld with the team's learned blocks, cached
# GUN3D_CACHE_S per (1 m spot, floor, entry), at most GUN3D_TICK_N searches per brain tick (more -> 'later': asked at the next pick, 1 s on) [D]
# (offline: bot10's 46 m walk took one 35 ms search - one per tick keeps a pick from adding more than that to a loop)
GUN3D_CACHE_S, GUN3D_TICK_N, GUN3D_EXP = 30.0, 1, 40000
gun3d_cache, gun3d_bud = {}, [None, 0]
def _gun_walk3d(x, y, z, ex, ey, ez, team, now):
    """-> walking length (m) from (x, y, z) to the gun entry (ex, ey, ez) on the building map, None (either end off the building map), inf (no
    route through the building) or 'later' (this tick's searches are spent)"""
    G = getattr(nav3d, "pg", None)
    if G is None: return None
    fy = y - nav3d_mod.FOOT_UP; s = G.nearest(x, fy, z, 1.5, 1.2); t = None
    if s is None: return None
    t = _gun_goal(G, ex, ey, ez)   # s8t332: the node nearest the entry in 3D (as _gun_bnode)
    if t is None: return None
    key = (team, round(x), round(z), round(fy), round(ex), round(ey), round(ez)); c = gun3d_cache.get(key)
    if c is not None and now - c[0] < GUN3D_CACHE_S: return c[1]
    if gun3d_bud[0] != now: gun3d_bud[0] = now; gun3d_bud[1] = 0
    if gun3d_bud[1] >= GUN3D_TICK_N: return "later"
    gun3d_bud[1] += 1
    raw = G.astar(s, t, max_exp=GUN3D_EXP, blocked=nav3d.blk(team) if hasattr(nav3d, "blk") else (nav3d.pblk.get(team) or set()))   # s8t459: + standing doors
    L = sum(math.dist(G.p(u), G.p(w)) for u, w in zip(raw, raw[1:])) if raw else float("inf")
    if len(gun3d_cache) > 2000: gun3d_cache.clear()
    gun3d_cache[key] = (now, L); ctx.inc("gun3d_search"); ctx.inc("gun3d_noroute" if not raw else "gun3d_route")
    return L
gunuse.walk3d = _gun_walk3d
# v59z207 making way in buildings (nav3d.py MW_ON): the step aside is driven by the mover; only a controlled soldier on foot that no gun / seat /
# climb test owns may be moved
nav3d.mover = mover; mover.n3 = nav3d; nav3d.stop_fn = lambda j: (ctx.send(f"ctl {j} 0 0 {CTL_MS}"), mv_stop(j))
nav3d.mw_ok = lambda j: (ab.controlled(j) and (ctx.bots.get(j) or {}).get("kind") == 2 and not (ctx.bots.get(j) or {}).get("bseat") and (ctx.bots.get(j) or {}).get("seated") != 1
                         and j not in gunner.st and j not in climb and j not in ctx.__dict__.get("seated", {}))

def spot_confirm(i, b, pl, now):
    """v48n: eyes still check - live view ray toward the threat from the spot's eye height, with a control ray down to the floor
    (alt-tab blinds object rays, REFERENCE 10). View blocked < 0.8 x VIEW_M with a good control -> spot marked bad (this run), re-pick."""
    y3, pose3, k3 = pl["slot3"]; brg = pl.get("brg")
    if brg is None: pl.pop("confirm_t", None); return
    he = holds.spots.heights[2] if pose3 == "crouch" else holds.spots.heights[0]; s_, c_ = math.sin(math.radians(brg)), math.cos(math.radians(brg)); V = spots_mod.VIEW_M
    rr = ctx.cast_batch({"sc": (i, (b["x"], y3 + 1.5, b["z"]), (0.0, -3.0, 0.0)),   # v48p: skip the bot's own body (REFERENCE: a ray started in the caster hits its body first)
                           "sv": (i, (b["x"], y3 + he, b["z"]), (s_ * V, 0.0, c_ * V))})
    sc, sv = rr.get("sc"), rr.get("sv")
    if not sc or sc[0] != 1 or abs(sc[1] - 1.5) > 0.4:
        n_ = pl.get("confirm_n", 0) + 1; pl["confirm_n"] = n_; ctx.inc("spot_confirm_blind")
        if ctx.stats.get("spot_blind_log", 0) < 40: ctx.inc("spot_blind_log"); ctx.log(f"SPOTBLIND bot{i} spot {k3} floor ray {sc!r} from y {y3 + 1.5:.2f} at ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f})")
        if n_ < 4: pl["confirm_t"] = now + 2.0
        else: pl.pop("confirm_t", None)
        return
    pl.pop("confirm_t", None)
    blocked = bool(sv) and sv[0] != 0 and sv[1] < 0.8 * V
    ctx.inc("spot_confirm_" + ("bad" if blocked else "ok"))
    if ctx.stats.get("spot_conf_log", 0) < 120:
        ctx.inc("spot_conf_log"); ctx.log(f"SPOTCHECK bot{i} spot {k3} {pose3} at ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) floor ray {sc[1]:.2f} view ray {'none' if not sv or sv[0] == 0 else '%.2f (kind %d)' % (sv[1], sv[0])} -> {'BAD' if blocked else 'ok'}")
    if blocked: holds.spots.bad.add(k3); holds.drop(i); hold_enter(i, b, pl, now)

from brainlib.hold import FLAGFIRST_ON as _FLAGFIRST506   # s8t506
HOLD_CAP_CHK_S = 1.0   # [D] v59z96: how often a holder asks whether its point became contested / calm
# v59z226 / s8t326 (brainlib/approach.py, switch defcover): a point holder (no squad position, not up at the flag) is checked against the expected approach
# every APPR_CHK_S while no enemy is known near the point; a slot APPR_REPOS_DEG off every live approach for APPR_SWING_S, picked APPR_COMMIT_S ago or more,
# is re-picked (in cover from the approach the fewest holders face); a smaller change of APPR_FACE_DEG or more turns him to it [D: commander DEF_REPOS_BRG 60 /
# DEF_SWING_S 12 - v59z120: positions re-picked every ~6 s were never reached (hold_assign 721 vs at_slot 190); 30 s = half the squad commitment]
APPR_CHK_S, APPR_REPOS_DEG, APPR_SWING_S, APPR_COMMIT_S, APPR_FACE_DEG = 2.0, 60.0, 12.0, 30.0, 10.0
APPR_MEM_FACE_DEG = 45.0   # [D] s8t326 review: a ring-slot holder turns to an enemy known near the point when this far off
def _hold_reslot(i, b, pl, now, why):
    for k_ in ("slot", "slot3", "at_slot", "confirm_t", "bw", "slot_path", "slot_direct", "slot_job", "wp2d_pts", "blocked", "sentry_up"): pl.pop(k_, None)
    holds.drop(i)
    if ctx.stats.get("hold_cap_log", 0) < 60: ctx.inc("hold_cap_log"); ctx.log(f"HOLDCAP bot{i} t{hits.team.get(i)} {pl['cp']}: {why} at ({b['x']:.1f},{b['z']:.1f})")
    hold_enter(i, b, pl, now)

def hold_step(i, b, pl, now):
    # v59z202 (facts at CP_CLIMB_NEAR_M: the screenshots' Allied holders in the trench / on the slope under the east-bunker flag, the door open since
    # 17:03:03): an attacker holding under a raised enemy flag (not climbed) checks every CP_CLIMB_HOLD_CHK_S whether the climb is open now (flag
    # CP_CLIMB_DY+ above, street door not a standing breach door) -> back to OBJ for that point, which climbs at once
    if CP_CLIMB_ON and not pl.get("climbed") and pl.get("cp") in NAV.cps and now - pl.get("climb_chk", 0.0) >= CP_CLIMB_HOLD_CHK_S \
            and hits.team.get(i) in (1, 2) and cps.owner.get(pl["cp"]) != hits.team.get(i) and not str(pl.get("dp_src") or "").startswith("ORDER"):   # v59z219: not a man under a player's order
        pl["climb_chk"] = now
        try:
            if _cp_climb_want(i, b, dict(cp=pl["cp"]), now):
                cpy_ = (getattr(cps, "ypos", {}) or {}).get(pl["cp"]); g_ = _cp_goal(pl["cp"], cpy_) if cpy_ is not None else None
                if g_ is not None and g_[1] - (b["y"] - nav3d_mod.FOOT_UP) >= CP_CLIMB_DY - 2.0 and _climb_door(g_, b)[0] is not None:
                    holds.drop(i); ctx.plan[i] = dict(state="OBJ", cp=pl["cp"], t0=now, target=None, why=f"objective {pl['cp']} - climb to the flag's floor (was holding under it)")
                    ctx.inc("cp_climb_from_hold")
                    if ctx.rn("cp_climb_from_hold") <= 40: ctx.log(f"CPCLIMB bot{i} {pl['cp']}: holding {cpy_ - b['y']:.1f} m under the flag at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) - the way up is open, climbs")
                    return
        except Exception as e_:
            ctx.inc("cp_climb_hold_exc")
            if ctx.rn("cp_climb_hold_exc") <= 3: ctx.log(f"CPCLIMB hold check exception bot{i}: {e_!r}")
    # v59z96 (USER test 4: defenders hold in cover outside the capture radius and enter it only when a capture starts): a holder whose slot
    # was picked for a calm own point takes a slot inside the radius as soon as the point is contested (hold.contested: an enemy known at
    # it, or the flag lost); one inside goes back out once the point is ours and calm again (CAP_CALM_S after the last enemy seen there)
    if "slot_calm" in pl and pl.get("slot") and now - pl.get("cap_chk", 0.0) >= HOLD_CAP_CHK_S and hits.team.get(i) in (1, 2):
        pl["cap_chk"] = now; con_ = holds.contested(pl["cp"], hits.team.get(i), now)
        cpx_ = NAV.cps.get(pl["cp"])
        in_r_ = cpx_ is not None and math.hypot(pl["slot"][0] - cpx_[0], pl["slot"][1] - cpx_[1]) <= cpx_[2]   # v59z97: a covered slot inside the radius is kept when the point is contested
        if con_ is not None and _FLAGFIRST506 and pl.get("defpos") and not in_r_ and con_.startswith("enemy") and not holds.flag_call(i, b, pl["cp"], hits.team.get(i), now): ctx.inc("hold_flagfirst_enough")   # s8t506: enough men at the flag, he keeps the squad's position
        elif con_ is not None and con_ != "off" and (pl["slot_calm"] or (_FLAGFIRST506 and pl.get("defpos") and con_.startswith("enemy") and not str(pl.get("dp_src") or "").startswith("ORDER"))) and not in_r_:
            ctx.inc("hold_capture_in"); _hold_reslot(i, b, pl, now, f"{con_} -> into the capture radius")
            if not pl.get("slot"): return
        elif con_ is None and not pl["slot_calm"]:
            ctx.inc("hold_capture_out"); _hold_reslot(i, b, pl, now, "point ours and calm -> back to cover outside the radius")
            if not pl.get("slot"): return
    ap_ = holds.__dict__.get("expect")   # v59z226 (rules at APPR_CHK_S): the slot against the expected approach of this round
    if ap_ is not None and ap_.on and pl.get("slot") and pl.get("brg") is not None and pl.get("defpos") is None and not pl.get("climbed") \
            and now - pl.get("app_chk", 0.0) >= APPR_CHK_S and hits.team.get(i) in (1, 2):
        pl["app_chk"] = now; ar_ = holds.app_check(pl["cp"], hits.team.get(i), now, pl["brg"])
        # s8t326 REVIEW: (a) a window-spot holder (slot3 / being confirmed) is never turned - spots.window checks torso cover in ONE sector (nb 16),
        # spot_confirm casts its view ray along pl['brg'] (a turned man got good windows black-listed) - he re-picks once the approach is a sector off;
        # (b) with an enemy known near the point (app_check None) a ring-slot holder at his slot faces that enemy when APPR_MEM_FACE_DEG or more off
        # (re-face only: no re-slot, the capture-radius rules stay) - holders spread to a side approach no longer keep their backs to a known attack
        w3_ = bool(pl.get("slot3") or pl.get("confirm_t"))
        lim_ = (360.0 / max(1, int(getattr(holds.spots, "nb", 16) or 16))) if w3_ else APPR_REPOS_DEG
        if ar_ is None and not w3_ and pl.get("at_slot"):
            mn_ = holds._mem_near(pl["cp"], hits.team.get(i), now)
            if mn_ is not None:
                mb_ = math.degrees(math.atan2(mn_[1] - b["x"], mn_[2] - b["z"]))
                if abs((mb_ - pl["brg"] + 180.0) % 360.0 - 180.0) >= APPR_MEM_FACE_DEG: pl["brg"] = mb_; ctx.inc("defc_face_mem")
        if ar_ is None or ar_[1] < lim_:
            pl.pop("app_sw", None)
            if ar_ is not None and not w3_ and pl.get("at_slot") and ar_[1] >= APPR_FACE_DEG: pl["brg"] = ar_[0]; ctx.inc("defc_face")
        else:
            s0_ = pl.setdefault("app_sw", now)
            if now - s0_ >= APPR_SWING_S and now - pl.get("slot_t", now) >= APPR_COMMIT_S:
                ctx.inc("defc_reslot"); pl.pop("app_sw", None); b0_ = pl["brg"]
                if ctx.stats.get("defc_reslot_log", 0) < 60: ctx.inc("defc_reslot_log"); ctx.log(f"DEFCRESLOT bot{i} t{hits.team.get(i)} {pl['cp']}: slot ({pl['slot'][0]:.1f},{pl['slot'][1]:.1f}) faces {b0_:.0f} deg, the expected approach is {ar_[0]:.0f} deg ({ar_[1]:.0f} off) for {now - s0_:.0f} s -> new slot")
                _hold_reslot(i, b, pl, now, f"expected approach {ar_[0]:.0f} deg, the slot faced {b0_:.0f}")
                if not pl.get("slot"): return
    if pl.get("slot3") and not pl.get("at_slot"):   # v48n: building window spot
        y3, pose3, k3 = pl["slot3"]; r_ = bwalk(i, b, pl, now, (pl["slot"][0], y3, pl["slot"][1]))
        if r_ is None and now - pl["slot_t"] <= max(HOLD_BWALK_S, pl.get("slot_walk_s", 0.0) + 20.0): return   # v59z40: far defence spots
        res = "arrived" if r_ == "DONE" else "fail" if r_ == "FAIL" else "timeout"
        if r_ == "FAIL" and (pl.get("bw") or {}).get("apart"):   # s8t510 APARTWAY (rule in brainlib/apartway.py)
            hold_unreach[i] = now; ctx.inc("hold_apart")
            if ctx.rn("hold_apart") <= 40: ctx.log(f"HOLDAPART bot{i} {pl['cp']} position ({pl['slot'][0]:.1f},{pl['slot'][1]:.1f}): only doors / tunnels / jumps lead out of here ({b['x']:.1f},{b['z']:.1f}) -> travels to the point by the walking tables, squad position ignored {HOLD_UNREACH_S:.0f} s")
            holds.drop(i); release(i); ctx.plan.pop(i, None); return
        if r_ == "FAIL" and holds.spots is not None:   # v48z12: no walkable route (e.g. only over a bridge, now impassable) -> spot bad this run, re-pick
            holds.spots.bad.add(k3); ctx.inc("hold_spot_unreach"); pl.pop("slot3", None); pl.pop("slot", None); holds.drop(i)
            ctx.log(f"HOLDSPOT bot{i} spot {k3} unreachable - marked bad, re-picking") if ctx.stats["hold_spot_unreach"] <= 30 else None
            hold_enter(i, b, pl, now); return
        pl["at_slot"] = now; ctx.inc("hold_spot_" + res); ctx.set_pose(i, pose3 if r_ == "DONE" else "crouch")
        if r_ == "DONE": pl["confirm_t"] = now + 1.2   # [D] after the pose change settled (latency median ~0.5 s, REFERENCE 3.3)
        if ctx.stats.get("hold_spot_log", 0) < 120: ctx.inc("hold_spot_log"); ctx.log(f"HOLDSPOT bot{i} {res} after {now - pl['slot_t']:.1f} s at ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) pose {pose3}")
    if pl.get("confirm_t") and now >= pl["confirm_t"]:
        spot_confirm(i, b, pl, now)
        if not pl.get("at_slot"): return
    if not pl.get("at_slot"):
        d = math.hypot(pl["slot"][0] - b["x"], pl["slot"][1] - b["z"])
        if d < 1.2 or now - pl["slot_t"] > pl.get("slot_walk_s", HOLD_WALK_S) or pl.get("blocked"):
            pl["at_slot"] = now; ctx.inc("hold_at_slot" if d < 1.2 else "hold_gave_up")
            pl.pop("blocked", None)
            # v59z78 (USER s8t147 pic 2: soldiers 'clumped up at main doing nothing'. FACT [V s8t147]: hold_gave_up 19 in 3.6 min; the six at
            # (1750,623) were ATTACKERS on their way to fire-and-movement positions 24-200 m off, could not get up a bank, gave up after the walk
            # time and crouched where they stood for 80-140 s): an attacker that gives up a fire-team position FM_GAVEUP_M or more away leaves the
            # bounds for FM_GAVEUP_S and walks to the objective like any other soldier [D]
            if d >= FM_GAVEUP_M and str(pl.get("dp_src", "")).startswith("FM") and commander is not None and getattr(commander, "fm", None) is not None:
                commander.fm.__dict__.setdefault("skip", {})[i] = now + FM_GAVEUP_S; ctx.inc("fm_gaveup_obj")
                if ctx.rn("fm_gaveup_obj") <= 40: ctx.log(f"FMGAVEUP bot{i} at ({b['x']:.1f},{b['z']:.1f}): fire-team position {d:.0f} m away not reached in {now - pl['slot_t']:.0f} s -> walks to {pl.get('cp')} on its own for {FM_GAVEUP_S:.0f} s")
                holds.drop(i); release(i); ctx.plan.pop(i, None); return
            ctx.set_pose(i, "crouch")
            if NAV3D and nav3d.off_passage(i, b, hits.team.get(i), now, "hold", pose_after="crouch"): ctx.inc("hold_off_passage")   # v59z207: not on a stair / walkers' passage
        else:
            # v48y (t96l bot16: ring slot (500.8,267.0) 2 m away behind a wall row the map knows (cells 268 blocked) - the straight drive pushed
            # into it for 50 s): not clear in a straight line -> grid A* path (nav.astar_xz), waypoints like hunt_step
            tgt = pl["slot"]
            if NAV is not None and HOLD_PATH and not pl.get("slot_direct"):
                if pl.get("slot_path") is None:
                    if NAV._clear(b["x"], b["z"], tgt[0], tgt[1]): pl["slot_direct"] = True
                    else:
                        # v59z53 (USER s8t99 screenshot: US bots pushing up a slope they cannot climb. FACTS [V s8t99 log + offline A* on the Iwo map]:
                        # bot38 / bot60 OBJHOLD 'squad defence' pushed into blocked slope cells at (864,1048) for 63 s (STUCKPOS 'pathmap blocked
                        # ahead 11111', 1-point path); hold_nopath 90 vs hold_path 128 - the 5000-expansion A* gave up: the slot 27 m away needs a
                        # 176 m walk around the ridge (8,805-22,045 expansions, 24-59 ms) -> no path -> straight walk into the slope): sliced search
                        # (HOLD_ASTAR_MAX, a shared HOLD_ASTAR_TICK budget per brain tick), the walking time from the route, and no route = hold here
                        j_ = pl.get("slot_job")
                        if j_ is None:
                            j_ = NAV.astar_start(b["x"], b["z"], tgt[0], tgt[1], HOLD_ASTAR_MAX); pl["slot_job"] = j_ if j_ is not None else False
                        if j_:
                            if hold_astar_bud[0] != now: hold_astar_bud[0] = now; hold_astar_bud[1] = HOLD_ASTAR_TICK
                            if hold_astar_bud[1] <= 0: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return
                            n0_ = j_["n"]; fin_ = NAV.astar_step(j_, hold_astar_bud[1]); hold_astar_bud[1] -= max(1, j_["n"] - n0_)
                            if not fin_: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return   # still searching: stand (a few ticks)
                        pp_ = j_["path"] if j_ else None; pl.pop("slot_job", None); pl["slot_path"] = pp_ or []; ctx.inc("hold_path" if pp_ else "hold_nopath")
                        if pp_:
                            L_ = 0.0; px_, pz_ = b["x"], b["z"]
                            for q_ in pp_: L_ += math.hypot(q_[0] - px_, q_[1] - pz_); px_, pz_ = q_
                            pl["slot_walk_s"] = max(pl.get("slot_walk_s", HOLD_WALK_S), L_ / 2.5 + 10.0); pl["slot_t"] = now
                            if L_ > 2.0 * math.hypot(tgt[0] - b["x"], tgt[1] - b["z"]) + 30.0: ctx.inc("hold_path_detour")
                        else:
                            if room_exit(i, b, now, True): pl["slot_path"] = None; return   # s8t494 ROOMEXIT
                            d_un = math.hypot(tgt[0] - b["x"], tgt[1] - b["z"]); ctx.inc("hold_slot_unreach")
                            atk_ = CLIMB_KEEP and (cps.owner.get(pl.get("cp")) != hits.team.get(i) or str(pl.get("dp_src") or "").startswith(("FM", "SIEGE")))   # v59z220: an attacker walks on
                            if atk_ and d_un <= HOLD_UNREACH_M: ctx.inc("hold_unreach_attacker")
                            if d_un > HOLD_UNREACH_M or (atk_ and not str(pl.get("dp_src") or "").startswith("ORDER") and math.hypot(NAV.cps[pl["cp"]][0] - b["x"], NAV.cps[pl["cp"]][1] - b["z"]) > NAV.cps[pl["cp"]][2]):   # v59z101; v59z220
                                hold_unreach[i] = now; ctx.inc("hold_unreach_travel")
                                if ctx.rn("hold_unreach_travel") <= 40: ctx.log(f"HOLDUNREACH bot{i} {pl['cp']} slot ({tgt[0]:.1f},{tgt[1]:.1f}) {d_un:.0f} m: no walking route (A* {HOLD_ASTAR_MAX}) -> travels to the point by the walking fields, squad position ignored {HOLD_UNREACH_S:.0f} s")
                                holds.drop(i); release(i); ctx.plan.pop(i, None); return
                            pl["at_slot"] = now; ctx.set_pose(i, "crouch")
                            if ctx.rn("hold_slot_unreach") <= 70: ctx.log(f"HOLDUNREACH bot{i} {pl['cp']} slot ({tgt[0]:.1f},{tgt[1]:.1f}) {math.hypot(tgt[0] - b['x'], tgt[1] - b['z']):.0f} m: no walking route (A* {HOLD_ASTAR_MAX}) - holds where it stands ({b['x']:.1f},{b['z']:.1f})")
                            if NAV3D and nav3d.off_passage(i, b, hits.team.get(i), now, "hold", pose_after="crouch"): ctx.inc("hold_off_passage")   # v59z207: not on a stair / walkers' passage
                            return
                pth = pl.get("slot_path") or []
                legsight.follow(NAV, i, b, pl, pth, HUNT_WP_M, now, ctx)   # s8t493 LEGSIGHT
                if pth: tgt = pth[0]; pl["wp2d_pts"] = pth[:6]
            pl["target"] = tgt; mover.step(i, b, pl, now); return
    if pl.get("brg") is None: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return
    # v59z80 SENTRY (USER s8t150: defenders should be 'overlooking the beach'; FACT: all 33 still holders were crouched, 26 could see none of
    # the US spots even standing - with a view slot (hold._view) a crouched holder behind its crest still sees nothing until somebody else
    # reports an enemy): a holder at a slot with a view stands up SENTRY_UP_S in every SENTRY_EVERY_S (each bot at its own time) and looks down
    # the threat bearing; what it sees goes to the team's memory, and the fight then starts from the slot (fire standing, cover crouched).
    # Not while it is being shot at (perception.danger) [D]
    if SENTRY_ON and (pl.get("slot_view") or 0.0) >= SENTRY_VIEW and pl.get("at_slot") and not pl.get("slot3"):
        up_ = ((now + i * 2.7) % SENTRY_EVERY_S) < SENTRY_UP_S
        if up_ and not pl.get("sentry_up") and perc.danger(i, b, now, hits): up_ = False
        if up_ != bool(pl.get("sentry_up")):
            pl["sentry_up"] = up_; ctx.set_pose(i, "stand" if up_ else "crouch"); ctx.inc("hold_sentry_up" if up_ else "hold_sentry_down")
    err = (pl["brg"] - b["hd"] + 180.0) % 360.0 - 180.0
    ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}")
    hold_nn(i, b, pl, now)

def hold_nn(i, b, pl, now):
    if now - pl.get("nn_t", 0) > 2.0:   # v44a metric: nearest same-team holder at this point, every 2 s per holder
        pl["nn_t"] = now; t = hits.team.get(i)
        ds = [math.hypot(o["x"] - b["x"], o["z"] - b["z"]) for j, o in ctx.bots.items() if j != i and hits.team.get(j) == t
              and (ctx.plan.get(j) or {}).get("state") == "OBJHOLD"]
        if ds: m = min(ds); ctx.inc("hold_nn_" + ("lt2" if m < 2 else "lt4" if m < 4 else "ge4"))

def goto_pick(now):
    """v47b: choose the test bots once (shortest walk to the open cell nearest the goal)."""
    gx, gy, gz, n, gteam = GOTO3D
    if MG_REAR: gx, gz = MG_REAR   # v49z MGTEST: walk to the open cell nearest the REAR approach point
    k = None
    for r in range(0, 16):
        k = NAV.open_k(gx, gz, r)
        if k is not None: break
    if k is None: ctx.log("GOTO3D no open pathmap cell within 15 m of the goal"); return
    f = NAV.point_field(k)
    if f is None: return
    cand = sorted((f[NAV.open_k(b["x"], b["z"])] if NAV.open_k(b["x"], b["z"]) is not None else 65535, i) for i, b in ctx.bots.items()
                  if b["kind"] == 2 and ab.controlled(i) and hits.team.get(i) in (1, 2) and (not gteam or hits.team.get(i) == gteam)
                  and b.get("terr") is not None and b["y"] - b["terr"] < 2.0)   # v48d (pre3: bots left upstairs by the last run were picked) - climbers start on the ground
    if not ctx.__dict__.get("goto_goalray"):   # v47k: what is at the goal (the target comes from a rotated copy of the building)
        ctx.goto_goalray = True
        gr = ctx.cast_batch({"gg": (-1, (gx, gy + 1.5, gz), (0.0, -4.0, 0.0))}).get("gg")
        ctx.log(f"GOTO3D goal check: down ray from {gy + 1.5:.1f} -> {'none' if not gr or gr[0] == 0 else f'floor {gy + 1.5 - gr[1]:.2f} (kind {gr[0]}, vt {gr[2]})'}")
    ok = [(d, i) for d, i in cand if d < 65535 and d <= 10 * GOTO_MAX_WALK_M and i not in goto_done_bots]
    need = n - len(goto_done_bots)   # every bot ever chosen counts (dead ones are not replaced)
    if need <= 0: ctx.goto_picked = True; return
    if not ok:   # v47m (g3j: no axis bot within 150 m, the pick gave up silently) - keep trying, say why
        if now - ctx.__dict__.get("goto_wait_log", 0) > 5:
            ctx.goto_wait_log = now
            ctx.log(f"GOTO3D waiting: {len(cand)} candidates, nearest walks {', '.join(f'{d / 10:.0f}' for d, _ in cand[:4])} m (limit {GOTO_MAX_WALK_M:.0f})")
        return
    for d, i in ok[:need]:
        goto_bots[i] = dict(sol=ctx.bots[i].get("sol"), t0=now, k=k, ax=NAV.x0 + k % NAV.w + 0.5, az=NAV.z0 + k // NAV.w + 0.5, phase="2d", done=False)
        ctx.log(f"GOTO3D bot{i} team {hits.team.get(i)} chosen, {d / 10:.0f} m walk to the approach cell ({goto_bots[i]['ax']:.1f},{goto_bots[i]['az']:.1f}), goal ({gx},{gy},{gz})")
        ctx.set_pose(i, "stand")   # v48m: test climbers travel standing (v95a bot6 kept its hold-slot crouch for the 67 m walk and the climb)
        goto_done_bots.add(i)

def mv_stop(i):
    """v47s: nav3d stands still -> stop the DLL per-frame drive too (ctl 0 does not cancel 'mv')."""
    if ctx.__dict__.get("mv_drive", {}).pop(i, None) is not None: ctx.send(f"mv {i} 0 0 0 0")
    if ctx.__dict__.get("wp_on", {}).pop(i, None) is not None: ctx.send(f"wp {i} 0 0")   # v47t: stop the DLL follower

def goto_step(i, b, pl, now):
    g = goto_bots[i]; gx, gy, gz, _, _ = GOTO3D
    if not g["done"] and b.get("sol") != g["sol"]:   # v47h (g3e: bot23 died, respawned at the base, the test kept steering the new soldier)
        g["done"] = True; ctx.inc("goto_died"); nav3d.st.pop(i, None); nav3d.waiting.pop(i, None)
        if MGTEST: goto_done_bots.discard(i); ctx.goto_picked = False   # v50a: t99a - the MGTEST bot died in the CP fight; pick another
        ctx.log(f"GOTO3D bot{i} DIED / respawned after {now - g['t0']:.0f} s (phase {g['phase']}) - test over for this bot")
    if g["done"]: goto_bots.pop(i, None); ctx.plan.pop(i, None); return
    if now - g["t0"] > GOTO_TIMEOUT_S:
        g["done"] = True; ctx.inc("goto_timeout"); ctx.log(f"GOTO3D bot{i} TIMEOUT at ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) phase {g['phase']} after {now - g['t0']:.0f} s"); return
    if g["phase"] == "2d":
        on_piece = False
        if nav3d.pg is not None:   # v48d: 2D -> building-graph hand-over as soon as the bot stands on the goal's walkable piece (entry nodes included)
            gk_, piece_ = nav3d._pre_goal((gx, gy, gz))
            on_piece = bool(piece_) and nav3d.pg.nearest(b["x"], b["y"] - nav3d_mod.FOOT_UP, b["z"], 1.0, 1.2, allow=piece_) is not None
        if MGTEST and math.hypot(g["ax"] - b["x"], g["az"] - b["z"]) < 2.5: g["phase"] = "final"; ctx.log(f"MGTEST bot{i} at the approach cell after {now - g['t0']:.0f} s, final approach to the entry ({gx},{gy},{gz})")
        elif on_piece or math.hypot(g["ax"] - b["x"], g["az"] - b["z"]) < 2.5:
            g["phase"] = "3d"; g["t3"] = now; ctx.log(f"GOTO3D bot{i} at the approach cell after {now - g['t0']:.0f} s - own-ray navigation from here")
        else:
            f = NAV.point_field(g["k"]); w = NAV.waypoint_f(f, None, b["x"], b["z"]) if f is not None else None
            if w is None: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); return
            pl.pop("arrive_m", None); pl.pop("walk", None)
            if [pl.pop(k_, None) for k_ in ("mvnav", "wpnav", "wp_pts")][:2] != [None, None]: mv_stop(i)
            pl["target"] = (w[0], w[1]); mover.step(i, b, pl, now); return
    if g["phase"] == "final":   # v49z MGTEST: walk at the entry pressing E (like a player) once within 1.6 m (3D); the game decides (entry radius 1.1 m)
        d = math.hypot(gx - b["x"], gz - b["z"]); d3 = math.dist((gx, gy, gz), (b["x"], b["y"], b["z"])); g.setdefault("tf", now)
        if b.get("bseat") == 1: return   # v49z: entered - mg_tick runs the gunner check
        if b.get("seated") == 1 or now - g["tf"] > 20.0:
            g["done"] = True; ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)
            if b.get("seated") == 1: mg_exit[i] = (now + MG_HOLD_S, False); ctx.inc("mg_seated")
            ctx.log(f"MGTEST bot{i} final phase over after {now - g['tf']:.1f} s: seated {b.get('seated')} veh {b.get('veh')} at ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) xz {d:.2f} / 3D {d3:.2f} m from the entry"); return
        if d3 < 1.6 and now - g.get("tu", 0) > 1.1:
            g["tu"] = now; ctx.send(f"use {i}"); ctx.inc("mg_use_sent")
            ctx.log(f"MGTEST bot{i} use at ({b['x']:.2f},{b['y']:.2f},{b['z']:.2f}) xz {d:.2f} / 3D {d3:.2f} m from the entry")
        tgt = (gx, gz)
        if MG_REAR and not g.get("rear_ok"):   # first leg: the rear approach point, then straight in to the entry
            if math.hypot(MG_REAR[0] - b["x"], MG_REAR[1] - b["z"]) < 0.5: g["rear_ok"] = True; ctx.log(f"MGTEST bot{i} at the rear point after {now - g['tf']:.1f} s")
            else: tgt = MG_REAR
        pl["arrive_m"] = 0.2; pl["target"] = tgt; mover.step(i, b, pl, now); return
    r = nav3d.step(i, b, pl, now, hits.team.get(i), goal=(gx, gy, gz))
    if r == "DONE":
        g["done"] = True; ctx.inc("goto_done"); st = nav3d.st.get(i, {})
        if st.get("cbrk"): ctx.set_pose(i, "stand"); st["cbrk"] = False   # v48g: no crouch-brake left over at the goal
        ctx.log(f"GOTO3D bot{i} REACHED the goal after {now - g['t0']:.0f} s ({now - g.get('t3', now):.0f} s own-ray), {st.get('scans', 0)} scans, {st.get('segs', 0)} segments")
        ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); return
    if r: pl["target"] = r; mover.step(i, b, pl, now)
    else: ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i)

def window_taken(i):
    """v49i: window spots in use by other bots (walking to one, fighting / watching from one, holders' window slots) -> [(x, floor y, z)]"""
    out = []
    for j, pj in ctx.plan.items():
        if j == i: continue
        if pj.get("state") == "WIN": out.append(pj["goal"])
        elif pj.get("win"): w_ = pj["win"]; out.append((w_["x"], w_.get("y", 0.0), w_["z"]))
    for j, v in holds.slots.items():
        if j != i and len(v) > 4: out.append((v[1], v[4], v[2]))
    return out
ctx.window_taken = window_taken
ctx.bwalk = bwalk; ctx.nav3d = nav3d   # s8t429 ROOFBOARD (crew.board_step)

def def_window(i, b, pl, now):
    """v49h (USER 2026-10-31: a bot taking fire / facing enemies from a direction goes to a second-storey window of a nearby building, holds and
    defends): hit within DEF_HIT_S, not already in cover (peek / side fight), window walk, heal, grenade or a fight search, at most once per
    DEF_COOL_S -> spots.best within DEF_R (3D) toward the threat bearing with the upper-storey bonus -> plan WIN with defend=True (keeps walking
    when that shooter dies or the threat is lost; then WINHOLD for WINHOLD_DEF_S)."""
    lh = hits.foot_hit(i)   # v59z117: not a hit from a plane
    if not lh or now - lh[0] > DEF_HIT_S or now - def_cool.get(i, -1e9) < DEF_COOL_S: return False
    st = pl.get("state") if pl else None
    if st in ("WIN", "WINHOLD", "HEAL", "GREN", "FSEARCH", "HUNT") or (pl and (pl.get("peek") or pl.get("side"))): return False
    def_cool[i] = now
    brg = math.degrees(math.atan2(b["t"][0] - b["x"], b["t"][2] - b["z"]))
    taken = window_taken(i)   # v49i
    sb = fighter.spots.best(b["x"], b["y"] - 1.0, b["z"], DEF_R, brg, taken, b["x"], b["y"] - 1.0, b["z"], up=True)
    if not sb: ctx.inc("defwin_none"); return False
    x_, y_, z_ = fighter.spots.p(sb[1]); release(i, now)
    ctx.plan[i] = dict(state="WIN", target=None, t0=now, why="taking fire: defend from a window", k=sb[1], goal=(x_, y_, z_), pose=sb[2], tk=b.get("tb"), defend=True, brg=brg)
    ctx.inc("defwin_start"); ctx.inc("defwin_up" if y_ - (b["y"] - 1.0) >= spots_mod.UPPER_M else "defwin_ground")
    if ctx.rn("winlog") < 80: ctx.inc("winlog"); ctx.log(f"bot{i} DEFWIN taking fire from {brg:.0f} deg -> window spot {sb[1]} ({x_:.1f},{y_:.1f},{z_:.1f}) {sb[2]}, {math.dist((x_, y_, z_), (b['x'], b['y'] - 1.0, b['z'])):.0f} m")
    return True

def early_window(i, b, pl, now):
    """v49o: enemies heard / reported to the team (not seen by this bot) EW_MIN_M..EW_MAX_M away -> before contact, a travelling or idle bot takes
    a window toward them (spots.best within EW_R, upper-storey bonus, storey crowding) and defends from it (WIN defend=True -> WINHOLD_DEF_S).
    Stairs are climbed only for this kind of purpose (droplinks.py removed upstairs travel links)."""
    if now - ew_chk.get(i, -1e9) < EW_CHK_S or now - ew_cool.get(i, -1e9) < EW_COOL_S: return False
    ew_chk[i] = now
    if pl is not None and (pl.get("state") != "OBJ" or pl.get("bld")): return False
    tm = perc._team(i); best = None
    for e, v in (perc.mem.get(tm) or {}).items():
        if now - v[3] > EW_MEM_S or (isinstance(e, int) and health.dead(e)): continue
        d = math.hypot(v[0] - b["x"], v[2] - b["z"])
        if EW_MIN_M <= d <= EW_MAX_M and (best is None or d < best[0]): best = (d, v)
    if best is None: return False
    if sum(1 for j, p in ctx.plan.items() if p.get("early") and perc._team(j) == tm) >= EW_TEAM_MAX: ctx.inc("ewin_cap"); return False
    ew_cool[i] = now
    brg = math.degrees(math.atan2(best[1][0] - b["x"], best[1][2] - b["z"]))
    # v49s (USER 2026-10-31: widen the search - t97k ewin_none 199 vs 20 starts; offline, 400 street points: a window within 20 m 23%, 30 m 43%,
    # 35 m 57%, 40 m 63%): search up to EW_R 35 m, but at least 15 m short of the known enemy (never a window beyond it) and >= 20 m [D]
    r_ = max(20.0, min(EW_R, best[0] - 15.0))
    sb = fighter.spots.best(b["x"], b["y"] - 1.0, b["z"], r_, brg, window_taken(i), b["x"], b["y"] - 1.0, b["z"], up=True)
    if not sb: ctx.inc("ewin_none"); return False
    x_, y_, z_ = fighter.spots.p(sb[1]); release(i, now)
    ctx.plan[i] = dict(state="WIN", target=None, t0=now, why="enemies reported: take a window early", k=sb[1], goal=(x_, y_, z_), pose=sb[2], tk=None, defend=True, brg=brg, early=True)
    ctx.inc("ewin_start"); ctx.inc("ewin_up" if y_ - (b["y"] - 1.0) >= spots_mod.UPPER_M else "ewin_ground")
    if ctx.rn("winlog") < 80: ctx.inc("winlog"); ctx.log(f"bot{i} EARLYWIN enemy known {best[0]:.0f} m at {brg:.0f} deg -> window spot {sb[1]} ({x_:.1f},{y_:.1f},{z_:.1f}) {sb[2]}, {math.dist((x_, y_, z_), (b['x'], b['y'] - 1.0, b['z'])):.0f} m")
    return True

def win_end(i, pl, now, why):
    ctx.inc("win_end_" + why); ew_cool[i] = now   # v49o: no early window right after leaving one
    if ctx.rn("winlog") < 80: ctx.inc("winlog"); ctx.log(f"WIN bot{i} end: {why} after {now - pl['t0']:.1f} s (spot {pl['k']})")
    release(i, now); ctx.plan.pop(i, None)

def win_hold(i, wk, now, why):
    """v49e (USER 2026-10-31: bots ran up to the top storey and straight back down - log: window fight on a heard target ended 'out of sight'
    after 1.5 s, objective_step -> nav3d PRE EXIT -> down, then a new WIN climbed again): after a window fight the bot WATCHES from its window"""
    release(i, now); ctx.plan[i] = dict(state="WINHOLD", target=None, t0=now, why=f"watching from window spot {wk['k']}", win=wk, early=wk.get("early"))   # v49o: early-window bots stay counted while they watch
    ctx.set_pose(i, wk["pose"]); ctx.inc("win_hold")
    if ctx.rn("winlog") < 80: ctx.inc("winlog"); ctx.log(f"WIN bot{i} holds window spot {wk['k']} ({why}), facing {wk['brg']:.0f}")

def win_hold_step(i, b, pl, now):
    """v49e: face the last threat bearing in the window pose; an enemy seen (< 0.5 s) -> fight from the window again; leave after WINHOLD_S
    without a sighting, or when the bot is no longer at the window (pushed / fell, > 2 m)."""
    wk = pl["win"]; sv = perc.seen.get(i)
    if math.hypot(wk["x"] - b["x"], wk["z"] - b["z"]) > 2.0: win_end(i, dict(pl, k=wk["k"]), now, "leftwindow"); return
    if sv is not None and now - sv[1] < 0.5 and b.get("t") is not None:
        wk["seen"] = now; ctx.inc("win_reengage"); p_ = wk["pose"]
        fighter.begin(i, now, f"window spot {wk['k']}: enemy seen", True, (p_, p_))   # v49i: window pose only
        wk["brg"] = math.degrees(math.atan2(b["t"][0] - b["x"], b["t"][2] - b["z"])); ctx.plan[i]["win"] = wk; return
    if now - wk["seen"] > wk.get("hold_s", WINHOLD_S): win_end(i, dict(pl, k=wk["k"]), now, "quiet"); return
    err = (wk["brg"] - b["hd"] + 180.0) % 360.0 - 180.0
    ctx.send(f"ctl {i} 0 {max(-1.0, min(1.0, err / 30.0)):.3f} {CTL_MS}"); ctx.inc("win_hold_ticks")

from brainlib import winwalk
def win_step(i, b, pl, now):
    """v49b (USER 2026-10-31: bots fight from upper floors): walk to the window spot chosen by fight._start_rays (bwalk: street map to the
    building piece, then the building walker); arrived -> pose of the spot + a fight from it (begin with fire = cover = that pose);
    no route -> spot bad this run; ends when the threat is gone / dead / within WIN_ABORT_M and seen (fight where it stands) / WIN_MAX_S."""
    tk = pl["tk"]; dfd = pl.get("defend"); winwalk.note(pl, b, now)
    if b.get("t") is None and not dfd and not winwalk.go_on(ctx, pl, now): win_end(i, pl, now, "threatgone"); return   # s8t498 WINWALK (rules at brainlib/winwalk.py)
    if isinstance(tk, int) and health.dead(tk) and not dfd: win_end(i, pl, now, "dead"); return
    if now - pl["t0"] > WIN_MAX_S:
        # s8t424 WINBAN (FACT [V bf42brain.log 18:25:46-18:29:50, Con Tien]: window spots 17210 / 17242 (1850,47-51,1163-1168) were picked 3 times;
        # each walker stuck at (1822.4,1154.2) 'SCAN .. wall toward the target x4 -> blocked', 'STILL .. 20 s', then 'end: timeout after 25.0 s' - a
        # timeout never marked the spot, so the next bot walked into the same wall): a walk that timed out more than WINBAN_M short of its spot
        # bans that spot for the run like a spot with no route [D]
        if WINBAN_ON and fighter.spots is not None and pl.get("goal") is not None and math.dist((b["x"], b["y"] - 1.0, b["z"]), pl["goal"]) > WINBAN_M:
            fighter.spots.bad.add(pl["k"]); ctx.inc("win_ban_timeout")
        win_end(i, pl, now, "timeout"); return
    sv = perc.seen.get(i)
    if sv is not None and now - sv[1] < 1.0 and b.get("t") is not None and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) < WIN_ABORT_M:
        win_end(i, pl, now, "close"); fighter.start(i, now, "window walk: enemy close", b); return
    r_ = bwalk(i, b, pl, now, pl["goal"])
    if r_ is None: ctx.inc("win_ticks"); return
    if r_ == "DONE" and dfd and b.get("t") is None:   # v49h: defensive window reached with no threat right now -> watch toward the fire's bearing
        ctx.inc("win_arrived"); ctx.inc("defwin_arrived")
        win_hold(i, dict(k=pl["k"], pose=pl["pose"], brg=pl.get("brg", b["hd"]), x=b["x"], y=b["y"] - 1.0, z=b["z"], since=now, seen=now, hold_s=WINHOLD_DEF_S, early=pl.get("early")), now, "defend"); return
    if r_ == "DONE" and b.get("t") is None:   # s8t498 WINWALK
        ctx.inc("win_arrived"); ctx.inc("win_walkon_there")
        win_hold(i, dict(k=pl["k"], pose=pl["pose"], brg=winwalk.bearing(pl, b), x=b["x"], y=b["y"] - 1.0, z=b["z"], since=now, seen=now, hold_s=WINHOLD_S), now, "lost sight on the way"); return
    if r_ == "DONE":
        ctx.inc("win_arrived"); ctx.set_pose(i, pl["pose"]); p_ = pl["pose"]
        if dfd: ctx.inc("defwin_arrived")
        if ctx.rn("winlog") < 80: ctx.inc("winlog"); ctx.log(f"WIN bot{i} at window spot {pl['k']} ({b['x']:.1f},{b['y']:.1f},{b['z']:.1f}) after {now - pl['t0']:.1f} s, pose {p_}")
        # v49d (t96t2: begin(..., ('stand', 'stand')) -> fight.engage COVER_S['stand'] KeyError every tick -> the whole tick aborted, all bots froze):
        # fire from the window pose, duck one pose lower (both pairs are regular find_spot combos)
        # v49i (USER screenshot: window bots mostly lying down - the crouch/prone duck cycle spent 1.8 of every 3.4 s prone, below the sill): window
        # fights keep the window pose the whole time (fire = cover pose; engage then never changes the pose)
        fighter.begin(i, now, f"window spot {pl['k']}", True, (p_, p_))
        ctx.plan[i]["win"] = dict(k=pl["k"], pose=p_, brg=math.degrees(math.atan2(b["t"][0] - b["x"], b["t"][2] - b["z"])), x=b["x"], y=b["y"] - 1.0, z=b["z"], since=now, seen=now,
                                  hold_s=WINHOLD_DEF_S if dfd else WINHOLD_S)
        return
    if fighter.spots is not None: fighter.spots.bad.add(pl["k"])
    win_end(i, pl, now, "noroute")

def flank_decide(i, b, pl, now):
    """v48z11 (USER 2026-10-31: a flanking bot weighs fighting where it stands against the chance of more kills on the flank; if the flank is
    worth more it keeps moving - engaging whoever fires on its route - instead of stopping). Re-decided every FD_HOLD_S (no flip-flop).
    fight value = how fast this bot's weapon kills the target here (PREF_TTK / modelled ttk at the distance, capped 1) x (1 if this bot sees it,
    FD_HEARD if only heard/reported) x FD_HIT if it was hit in the last 3 s (disengaging under accurate fire is costly).
    flank value = FD_BASE + FD_ANG x flank width (|via angle| / 150, capped 1) x (1 - FD_REM x remaining / initial path length) (a wide flank
    close to its end is worth most). + uniform noise +-FD_NOISE (variability). [D] all weights - tune from the fd_* counters."""
    fd = pl.get("fd")
    if fd and now - fd[0] < FD_HOLD_S: return fd[1]
    d = math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])); sv = perc.seen.get(i); seen = sv is not None and sv[0] == b.get("tb") and now - sv[1] < 1.0
    w = weapons.stats(i); tt = weapons_mod.ttk(d, w) if (w and w.get("damage") and w.get("rpm") and w.get("spread_deg")) else None
    fight = (min(1.0, weapons_mod.PREF_TTK / tt) if tt and tt != float("inf") else (0.5 if tt is None else 0.0)) * (1.0 if seen else FD_HEARD)
    lh = hits.foot_hit(i)   # v59z117: not a hit from a plane
    if lh and now - lh[0] < 3.0: fight *= FD_HIT
    rem = _plen(b, pl.get("via_path"), pl["via"]); tot = max(pl.get("via_len0") or rem, 1.0)
    flank = (FD_BASE + FD_ANG * min(abs(pl.get("via_ang", 0.0)), 150.0) / 150.0) * (1.0 - FD_REM * min(rem / tot, 1.0))
    # v59z121 (USER 2026-11-17: 'The flanking can be improved in both base game as well as mods'. FACT [V log 01:09-01:15 FH Fall Weiss]: 60
    # FLANKDECIDE lines, the choice changed between consecutive decisions of one bot 17 times in 45 - values a few hundredths apart (fight 0.31
    # vs flank 0.33) and a fresh +-FD_NOISE draw every FD_HOLD_S 2 s: a flanking bot stopped to fight and walked on again every few seconds):
    # one noise draw per flank (kept in the plan), and the choice already made changes only when the other side leads by FD_SWITCH [D]
    noise = pl.setdefault("fd_noise", random.uniform(-FD_NOISE, FD_NOISE)); prev_ = fd[1] if fd else None
    if prev_ == "flank": ch = "fight" if fight > flank + noise + FD_SWITCH else "flank"
    elif prev_ == "fight": ch = "flank" if flank + noise > fight + FD_SWITCH else "fight"
    else: ch = "flank" if flank + noise > fight else "fight"
    if prev_ is not None and ch != prev_: ctx.inc("fdec_switch")
    pl["fd"] = (now, ch); ctx.inc("fdec_" + ch); ctx.inc("fdlog")
    if ctx.rn("fdlog") <= 60: ctx.log(f"FLANKDECIDE bot{i} {ch}: fight {fight:.2f} (d {d:.0f} m, ttk {tt if tt is None else round(tt, 2)}, seen {seen}) vs flank {flank:.2f} (angle {pl.get('via_ang', 0):.0f}, {rem:.0f}/{tot:.0f} m left) noise {noise:+.2f}")
    return ch

def _ls_log(s):
    if ctx.rn("legsight_replan") <= 60: ctx.log(s)

def flank_step(i, b, pl, now):
    """v48z11: walk on along the via path; while a threat is visible the DLL aims at it and fires when the line is clear (fighter.combat_move)"""
    if legsight.LEGSIGHT_ON and not pl.get("via_path"):   # s8t493 LEGSIGHT (5) (rules in legsight.py): no route yet / none found is no reason to walk straight there - the objective walk plans it (coarse route first) or drops the flank
        ctx.inc("legsight_flankplan"); objective_step(i, b, pl, now); return
    if pl.get("via_path") is None:
        pp_ = NAV.astar_xz(b["x"], b["z"], pl["via"][0], pl["via"][1]); pl["via_path"] = pp_ or []
    vp = pl["via_path"]
    legsight.pop(NAV, b["x"], b["z"], vp, HUNT_WP_M, pl, now); g = legsight.check(NAV, i, b, pl, vp[0], now, ctx.inc, _ls_log) if vp else (pl["via"][0], pl["via"][1])   # s8t493 LEGSIGHT
    if math.hypot(pl["via"][0] - b["x"], pl["via"][1] - b["z"]) < VIA_REACH_M: objective_step(i, b, pl, now); return
    pl["target"] = g
    if fighter.combat_move(i, b, pl, now, g): ctx.inc("fdec_cmove"); _driven(i)   # s8t481 SWEEPSKIP
    else: mover.step(i, b, pl, now); ctx.inc("fdec_walk")

def hunt_end(i, pl, now, why):
    ctx.inc(f"hunt_end_{why}"); ctx.inc("huntendlog")
    if ctx.rn("huntendlog") <= 60: ctx.log(f"bot{i} HUNT end: {why} after {now - pl['t0']:.1f} s (target {pl['tk']})")
    if why != "seen": fighter.__dict__.setdefault("perc_cool", {})[i] = (pl["tk"], now)   # v41r guard: no perceived fight on it right away
    release(i, now); ctx.plan.pop(i, None)

def hunt_step(i, b, pl, now):
    """v48w (USER 2026-10-31): walk toward a target no spot within 16 m could see (grid A* on the 2D nav, waypoints driven by mover.step)
    until this bot sees it (-> fight), the target changes / dies, it is reached, the path fails or HUNT_MAX_S."""
    tk = pl["tk"]; sv = perc.seen.get(i)
    if sv is not None and sv[0] == tk and now - sv[1] < 1.0:
        # v59z193 (s8t284 sim Tobruk s2, game 11-19 00:30 + 11-22 02:42: seen while b['t'] was None -> fight.find_spot crashed the tick
        # 'cannot unpack non-iterable NoneType'): start the fight only with a threat point, else keep walking this tick
        if b.get("t") is not None: hunt_end(i, pl, now, "seen"); fighter.start(i, now, "hunt: target seen", b); return
        ctx.inc("hunt_seen_no_t")
    tb = b.get("tb")
    if tb is not None and tb != tk:
        # v48z7 (USER 2026-10-31, t96n: 151 of 159 hunts ended 'newtarget', all < 5 s - perception.pick switches to the nearest heard enemy):
        # the hunt keeps its target unless this bot actually SEES the new one
        if sv is not None and sv[0] == tb and now - sv[1] < 1.0: hunt_end(i, pl, now, "newtarget_seen"); return
        ctx.inc("hunt_keep_target")
    mv_ = (perc.mem.get(perc._team(i)) or {}).get(tk)   # v48z7: follow the hunted target while the team knows it (< HUNT_MEM_S)
    if mv_ is not None and now - mv_[3] < HUNT_MEM_S:
        o_ = perc._obj(tk)
        if o_ and math.dist((o_["x"], o_["z"]), pl["goal"]) > HUNT_REPATH_M: pl["goal"] = (o_["x"], o_["z"]); pl["path"] = None; ctx.inc("hunt_repath_mem")
    if isinstance(tk, int) and health.dead(tk): hunt_end(i, pl, now, "dead"); return
    if now - pl["t0"] > pl.get("tmax", HUNT_MAX_S): hunt_end(i, pl, now, "timeout"); return   # s8t396: an intruder hunt walks far (objmode INTRUDER tmax)
    if pl.get("blocked"): hunt_end(i, pl, now, "stuck"); return
    if tb == tk and b.get("t") is not None:
        g = (b["t"][0], b["t"][2])
        if math.dist(g, pl["goal"]) > HUNT_REPATH_M: pl["goal"] = g; pl["path"] = None; ctx.inc("hunt_repath")
    if math.dist((b["x"], b["z"]), pl["goal"]) < HUNT_NEAR_M: hunt_end(i, pl, now, "reached"); return
    if pl["path"] is None:
        p = NAV.astar_xz(b["x"], b["z"], pl["goal"][0], pl["goal"][1]) if NAV is not None else None
        if not p: hunt_end(i, pl, now, "nopath"); return
        pl["path"] = p; ctx.inc("hunt_paths")
    pth = pl["path"]
    legsight.follow(NAV, i, b, pl, pth, HUNT_WP_M, now, ctx)   # s8t493 LEGSIGHT
    if not pth: hunt_end(i, pl, now, "reached"); return
    pl["target"] = pth[0]; pl["wp2d_pts"] = pth[:6]; mover.step(i, b, pl, now); ctx.inc("hunt_ticks")

HUMANVEH_S = 1.0   # [D] v59z39 human vehicle recorder period
HV_LINE_OFF_M, HV_LINE_DEG, HV_LINE_EARLY_M = 6.0, 15.0, 50.0   # [D] s8t420 TAXI LINE: the human's final straight run (see human_veh_rec)
_hvr = {"t": 0.0, "root": None, "t0": 0.0}
HV_TAXI_MIN_M = 15.0   # [D] s8t422: a lift-off whose run started this far from the stand (or after backing up) keeps the taxi as a route
def human_taxi_save(v, s_, l_, air_):
    """s8t422 TAXI2 (USER 2026-12-11: 'I gave an example of how to taxi around said empty plane'; rules in brainlib/taxisim.py): the human's
    ground track from the stand (HUMANVEH_S samples, backing up kept as back legs) to the start of his take-off run, then his line -> a stored
    route of that stand in Maps/<level>/human_taxi.json (newest per stand: template, position within 4 m, heading within 15 deg); bots taking
    off from that stand try it first (air.taxi_db), simulated against what stands there now"""
    tx_ = _hvr.get("tx")
    if not tx_ or tx_.get("root") != v["root"] or not tx_.get("pts"): return
    pts = tx_["pts"]; x0, z0, h0 = pts[0]; tpl = (v.get("name") or "").lower()
    j = min(range(len(pts)), key=lambda k: math.hypot(pts[k][0] - s_[0], pts[k][1] - s_[1]))
    legs = taxisim.track_legs(pts[:j + 1])
    if math.hypot(s_[0] - x0, s_[1] - z0) < HV_TAXI_MIN_M and not any(lg[0] == "back" for lg in legs):
        ctx.log(f"HUMANVEH TAXI {v.get('name')}: the run started {math.hypot(s_[0] - x0, s_[1] - z0):.0f} m from the stand ({x0:.0f},{z0:.0f}) - no taxi route kept"); return
    legs = legs + [("line", (s_[0], s_[1], math.degrees(math.atan2(l_[0] - s_[0], l_[1] - s_[1]))))]
    path = os.path.join(HERE, "Maps", LEVEL, "human_taxi.json")
    try: d = json.load(open(path))
    except (OSError, ValueError): d = {}
    st = [e for e in (d.get("stands") or []) if not (e.get("tpl") == tpl and math.hypot(e.get("x", 0) - x0, e.get("z", 0) - z0) < 4.0 and abs((e.get("hd", 0) - h0 + 180.0) % 360.0 - 180.0) < 15.0)]
    st.append(dict(tpl=tpl, x=round(x0, 1), z=round(z0, 1), hd=round(h0, 1), legs=taxisim.legs_json(legs), label=f"the human's {tpl} taxi", when=time.strftime("%Y-%m-%d %H:%M")))
    d["stands"] = st
    try:
        with open(path + ".tmp", "w") as f_: json.dump(d, f_, indent=1)
        os.replace(path + ".tmp", path)
    except OSError as e_: ctx.log(f"HUMANVEH TAXI {path} not written: {e_!r}"); return
    air_.__dict__.pop("_taxidb", None); ctx.inc("humanveh_taxi_saved")
    ctx.log(f"HUMANVEH TAXI {v.get('name')} from its stand ({x0:.0f},{z0:.0f}) heading {h0:.0f}: {len(pts[:j + 1])} track points -> {taxisim.legs_json(legs)} - saved (human_taxi.json, {len(st)} stand(s))")
def human_veh_rec(now):
    """v59z39 (USER s8t73: 'The AI tanks are still not very effective. Watch what I did when I got into a tank to help train the AI maybe? I single
    handedly killed 2 tanks and 15+ infantry.' FACT: the s8t73 log has nothing about the human's vehicle - there was no recorder). Every HUMANVEH_S
    while the human crews a vehicle: one HUMANVEH line (position, speed, hull heading, health, known enemies around it, own infantry near it);
    hits the human scores come from hits.py HUMANHIT. Logging only."""
    if now - _hvr["t"] < HUMANVEH_S or not VEH_ON: return
    _hvr["t"] = now; ht = human.team if human is not None else None
    v = next((v_ for v_ in veh.v.values() if "H" in (v_.get("crew") or [])), None)
    if v is None:
        if _hvr["root"] is not None: ctx.log(f"HUMANVEH left {_hvr['name']} after {now - _hvr['t0']:.0f} s"); _hvr["root"] = None
        return
    if v["root"] != _hvr["root"]: _hvr.update(root=v["root"], t0=now, name=v.get("name")); ctx.log(f"HUMANVEH entered {v.get('name')} ({v.get('vtype')}) team {ht}")
    # v59z123: a human's ground take-off teaches the bots that plane type's run (air.learn_run): standstill point -> 3 m above it [D]
    air_ = getattr(getattr(crew, "naval", None), "air", None)
    if air_ is not None and v.get("vtype") in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber") and not ((crew.data(v) or {}).get("phys") or {}).get("heli"):   # s8t420: not helicopters
        # s8t420 TAXI LINE (USER 2026-12-11: 'a little showcase with an American fighter jet showing how to taxi to the runway and then take off'.
        # FACTS [V bf42brain.log 13:40:55-13:41:16]: HUMANVEH F4usaf from its stand (1410,52,67) north, turned 28 -> 88 deg at (1417-1445, 125-139),
        # ran 90-101 deg, (1596,60,125) at 13:41:13 - yet no AIRRUN / AIRLINE line (nor for his Huey); and the old rule measured the run from the
        # STAND, so a taxi would have made a 194 m 'run' heading 72 that no strip has): the ground track is kept (1 point per HUMANVEH_S); at the
        # lift-off the run starts at the earliest track point from which the rest of the track keeps within HV_LINE_OFF_M of the straight line to
        # the lift-off point and whose heading is within HV_LINE_DEG of it (the taxi and the turn onto the strip are cut off); HUMANVEH LIFTOFF
        # logs every lift-off this sees (and why one was not learned) [D]
        trk_ = _hvr.setdefault("trk", [])
        tx_ = _hvr.get("tx"); h_ = math.degrees(math.atan2(v.get("fx", 0.0), v.get("fz", 1.0)))   # s8t422 TAXI2: the whole ground track from the stand (human_taxi_save)
        if tx_ is None or tx_.get("root") != v["root"]:
            ok_ = v.get("speed", 0.0) < 1.0 and crew.naval.craft_ship(v) is None
            _hvr["tx"] = dict(root=v["root"], y=v.get("y", 0.0), pts=[(v["x"], v["z"], h_)] if ok_ else None)
        elif tx_.get("pts") and abs(v.get("y", 0.0) - tx_["y"]) < 1.5 and math.hypot(v["x"] - tx_["pts"][-1][0], v["z"] - tx_["pts"][-1][1]) >= 0.5:
            tx_["pts"].append((v["x"], v["z"], h_)); del tx_["pts"][1:-400]
        if crew.naval.craft_ship(v) is not None: _hvr["p0"] = None; trk_.clear()   # deck take-offs are not ground runs
        elif v.get("speed", 0.0) < 2.0 and (_hvr.get("p0") is None or abs(v.get("y", 0.0) - _hvr["p0"][1]) < 1.0):
            _hvr["p0"] = (v["x"], v.get("y", 0.0), v["z"], v["root"]); trk_[:] = [(v["x"], v["z"], math.degrees(math.atan2(v.get("fx", 0.0), v.get("fz", 1.0))))]
        elif _hvr.get("p0") and _hvr["p0"][3] == v["root"] and v.get("y", 0.0) > _hvr["p0"][1] + 3.0:
            lx_, lz_ = v["x"], v["z"]; s_ = (_hvr["p0"][0], _hvr["p0"][2]); why_ = "from the stand (no straight run found on the track)"
            for j_ in range(len(trk_)):   # earliest start of the final straight run
                cx_, cz_, ch_ = trk_[j_]; L_ = math.hypot(lx_ - cx_, lz_ - cz_)
                if L_ < 20.0: break
                ux_, uz_ = (lx_ - cx_) / L_, (lz_ - cz_) / L_; hl_ = math.degrees(math.atan2(ux_, uz_))
                if abs((ch_ - hl_ + 180.0) % 360.0 - 180.0) > HV_LINE_DEG: continue
                if all(abs((px_ - cx_) * uz_ - (pz_ - cz_) * ux_) <= HV_LINE_OFF_M for px_, pz_, _h in trk_[j_ + 1:]):
                    s_ = (cx_, cz_); why_ = f"straight run from track point {j_ + 1} of {len(trk_)} (taxi cut off)" if j_ > 0 else "straight from the stand"
                    # the line's heading from the first HV_LINE_EARLY_M of the run (the human drifted 90 -> 101 deg before the lift-off; the strip runs ~90)
                    e_ = next(((px_, pz_) for px_, pz_, _h in trk_[j_ + 1:] if math.hypot(px_ - cx_, pz_ - cz_) >= HV_LINE_EARLY_M), None)
                    if e_ is not None:
                        en_ = math.hypot(e_[0] - cx_, e_[1] - cz_); lx_, lz_ = cx_ + (e_[0] - cx_) / en_ * L_, cz_ + (e_[1] - cz_) / en_ * L_
                    break
            ctx.log(f"HUMANVEH LIFTOFF {v.get('name')} at ({v['x']:.0f},{v.get('y', 0.0):.0f},{v['z']:.0f}): run start ({s_[0]:.0f},{s_[1]:.0f}), {math.hypot(lx_ - s_[0], lz_ - s_[1]):.0f} m heading {math.degrees(math.atan2(lx_ - s_[0], lz_ - s_[1])):.0f} - {why_}")
            air_.learn_run((v.get("name") or "").lower(), math.hypot(lx_ - s_[0], lz_ - s_[1]), "human")
            air_.learn_line((v.get("name") or "").lower(), s_[0], s_[1], lx_, lz_, "human"); _hvr["p0"] = None; trk_.clear()   # v59z129
            human_taxi_save(v, s_, (lx_, lz_), air_)   # s8t422 TAXI2
        elif _hvr.get("p0") and _hvr["p0"][3] == v["root"] and v.get("y", 0.0) <= _hvr["p0"][1] + 1.5:
            trk_.append((v["x"], v["z"], math.degrees(math.atan2(v.get("fx", 0.0), v.get("fz", 1.0))))); del trk_[:-240]
    else: _hvr["p0"] = None; _hvr.get("trk", []).clear()
    x, z = v["x"], v["z"]; hd = math.degrees(math.atan2(v.get("fx", 0.0), v.get("fz", 1.0))); ctx.inc("humanveh_s")
    if SPLASH_ON and v.get("vtype") in ("VTATGun", "VTDefGun") and ht in (1, 2) and now - perc.last_shot.get("H", -1e9) < 2.0: _splash_gun(v, 3 - ht, now, f"the human firing {v.get('name')}")   # v59z227 (brainlib/splash.py); s8t327 review: narrow-arc guns only - a turret's cone comes from its hits / losses (SPLASH_TURRET_HALF_DEG)
    # v59z57: the player's drives through learned vehicle cells are counted in humanrec._drive (every human, 0.5 s)
    foes = [(m[0], m[2]) for e, m in (perc.mem.get(ht) or {}).items() if now - m[3] < 12.0] if ht in (1, 2) else []
    armour = [(w["x"], w["z"], w.get("name")) for w in (veh.known_for(ht, now) if ht in (1, 2) else []) if crew.own_team(w) not in (None, 0, ht) and veh.occupied(w)]
    df = sorted(math.hypot(fx - x, fz - z) for fx, fz in foes); da = sorted((math.hypot(ax - x, az - z), n) for ax, az, n in armour)
    nb = lambda q: (round(math.degrees(math.atan2(q[0] - x, q[1] - z)) - hd + 180) % 360 - 180)
    fn = min(foes, key=lambda q: math.hypot(q[0] - x, q[1] - z)) if foes else None
    own_inf = sum(1 for j, bj in ctx.bots.items() if bj.get("kind") == 2 and hits.team.get(j) == ht and math.hypot(bj["x"] - x, bj["z"] - z) < 30.0)
    ctx.log(f"HUMANVEH {v.get('name')} ({x:.0f},{v.get('y', 0):.0f},{z:.0f}) spd {v.get('speed', 0.0):.1f} hd {hd:.0f} hp {v.get('hp')} | enemy inf known "
            f"{sum(1 for q in df if q < 50)}/{sum(1 for q in df if q < 100)}/{sum(1 for q in df if q < 200)} within 50/100/200 m"
            + (f", nearest {df[0]:.0f} m at {nb(fn):+d} deg off the hull" if fn else "")
            + (f" | armour nearest {da[0][1]} {da[0][0]:.0f} m" if da else "") + f" | own inf within 30 m {own_inf}")

# v59z179 REACTION FIRST (USER 2026-11-24: 'we should aim to keep the ms reaction time for the DLL at 33 ms and the brain no more than 15 ms. Are there
# anyways to optimize and lower the brain delay? Ideally, we get it as low as possible so the AI reacts as fast as possible. Make sure all updates
# committed retain this delay'). FACTS [V game log 23:47-00:08]: TIMING pump 10 / pre 10 / plan 13 ms; [V code] every command goes out the moment it
# is sent (core.send -> sendto), the per-bot loop plans the bots that SEE an enemy first (_prio) - so a fighting bot's orders wait for all of 'pre'
# first; [V sim profile v59z178, results\prof_v178.txt]: in 'pre' the vehicle route slice (vnav.step ~15 ms profiled per call), threat fields, the
# commander, spawn / kit picks, lane fields and the survey need no result in the same tick. RULE [D]: that work runs after the per-bot loop
# (tick_post, results one loop later); TIMESEC (every 60 s) times every section; TIMING adds post and react = state packet -> the last bot that
# sees an enemy has its orders.
TSEC = {}; _TS = [0.0]
_TL, _BT = [], []   # v59z193 (s8t284: plan stalls 0.2-1.2 s in real Mimoyecques rounds, no hot spot in the profile): this loop's sections / per-bot
#                    times (bot, state at its turn) -> the SLOW line names the biggest ones
def _mk(name):
    t_ = time.perf_counter(); TSEC[name] = TSEC.get(name, 0.0) + (t_ - _TS[0]); _TL.append((t_ - _TS[0], name)); _TS[0] = t_

def tick_post(now):
    """v59z179: the part of the tick no bot needs in this tick (see REACTION FIRST) - runs after the per-bot loop, before the ray flush"""
    _TS[0] = time.perf_counter()
    try: human_veh_rec(now)
    except Exception as e_: ctx.inc("humanveh_exc"); (ctx.stats.get("humanveh_exc", 0) <= 3) and ctx.log(f"HUMANVEH exception {e_!r}")
    if commander is not None:   # v59z38: squads + tasks every CMD_S, chat queue
        try:   # review s8t339: the radio has its own counter (the circuit breaker switches off the part that throws, brainlib/breaker.py)
            if getattr(commander, "radio", None) is not None: commander.radio.tick(now)
        except Exception as e_: ctx.inc("radio_exc"); (ctx.stats.get("radio_exc", 0) <= 3) and ctx.log(f"RADIO tick exception {e_!r}")
        try:
            commander.tick(now)
        except Exception as e_: ctx.inc("cmd_exc"); (ctx.stats.get("cmd_exc", 0) <= 3) and ctx.log(f"CMD tick exception {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-600:])
    if scorecard is not None:   # v59z47
        try: scorecard.tick(now)
        except Exception as e_: ctx.inc("score_exc"); (ctx.stats.get("score_exc", 0) <= 3) and ctx.log(f"SCORE tick failed {e_!r}")
    if humanrec is not None:
        try: humanrec.tick(now)
        except Exception as e_: ctx.inc("hr_exc"); (ctx.stats.get("hr_exc", 0) <= 3) and ctx.log(f"HUMANREC tick failed {e_!r}")
    try: _absched_tick(now)
    except Exception as e_: ctx.inc("absched_exc"); (ctx.stats.get("absched_exc", 0) <= 3) and ctx.log(f"ABSCHED tick failed {e_!r}")
    if roundsum is not None:
        try: roundsum.tick(now)
        except Exception as e_: ctx.inc("rs_exc"); (ctx.stats.get("rs_exc", 0) <= 3) and ctx.log(f"ROUNDSUM tick failed {e_!r}")
    try: sys.modules["brainlib.navauto"].bake_poll(ctx.log) if "brainlib.navauto" in sys.modules else None   # s8t369 (brainlib/navauto.py BAKE): the NAVLEARN background bake's completion line
    except Exception as e_: ctx.inc("navbake_exc"); (ctx.stats.get("navbake_exc", 0) <= 3) and ctx.log(f"NAVLEARN bake poll failed {e_!r}")
    if tickets is not None:   # v59z53 live tickets (replaces the v59z52 GLDUMP probe: the ticket fields were found by disassembly)
        try: tickets.tick(now)
        except Exception as e_: ctx.inc("tk_exc"); (ctx.stats.get("tk_exc", 0) <= 3) and ctx.log(f"TICKETS tick failed {e_!r}")
    if crew.naval is not None and getattr(crew.naval, "seatswap", None) is not None:   # v59z49
        try: crew.naval.seatswap.tick(now)
        except Exception as e_: ctx.inc("seatswap_exc"); (ctx.stats.get("seatswap_exc", 0) <= 5) and ctx.log(f"SEATSWAP tick failed {e_!r}")
    if commander is not None and commander.learn is not None:   # v59z48
        try: commander.learn.tick(now)
        except Exception as e_: ctx.inc("cmdlearn_exc"); (ctx.stats.get("cmdlearn_exc", 0) <= 3) and ctx.log(f"CMDLEARN tick failed {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
    if now - globals().get("_inq_t", -1e9) > INQ_EVERY_S:   # v59z140 + DLL v104q: input queue fill on/off + counts (INQSTAT)
        globals()["_inq_t"] = now; ctx.send(f"inqfill {2 if INQ_PLANES else (1 if INQ_FILL else 0)}"); ctx.send(f"inqfix {1 if INQ_FIX else 0}"); ctx.send("inqstat"); ctx.send(f"drvprobe {1 if DRV_PROBE else 0}")
    if objmode is not None:   # s8t371: target hp poll (DLL v105w objs +template) / status line
        try: objmode.tick(now)
        except Exception as e_: ctx.inc("objmode_exc"); (ctx.stats.get("objmode_exc", 0) <= 3) and ctx.log(f"OBJMODE tick failed {e_!r}")
    if CREW_ON and VEH_ON and commander is not None:   # s8t374 FIELD JOBS (brainlib/objfield.py): airfield waiters, raid guard
        try:
            if _objfield is None:
                from brainlib.objfield import ObjField as _ObjField
                globals()["_objfield"] = _ObjField(ctx, crew, veh, commander, spawnsel)
            _objfield.tick(now)
        except Exception as e_: ctx.inc("objfield_exc"); (ctx.stats.get("objfield_exc", 0) <= 3) and ctx.log(f"OBJFIELD tick failed {e_!r}")
    try: spawnsel.tick(now)   # v59r
    except Exception as e_: ctx.inc("spawnsel_exc"); (ctx.stats.get("spawnsel_exc", 0) <= 3) and ctx.log(f"SPAWNSEL tick failed {e_!r}")
    if kitsel is not None:   # v59z43; v59z111: AFTER spawnsel - a changed spawn plan (plane / crew seat) changes the kit preference in the same pass
        try: kitsel.tick(now)
        except Exception as e_: ctx.inc("kitsel_exc"); (ctx.stats.get("kitsel_exc", 0) <= 3) and ctx.log(f"KITSEL tick failed {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-400:])
    if breach is not None:   # v59z198: door probes + breacher choice (brainlib/breach.py)
        try: breach.tick(now)
        except Exception as e_: ctx.inc("breach_exc"); (ctx.stats.get("breach_exc", 0) <= 3) and ctx.log(f"BREACH tick failed {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-500:])
    _mk("post_books_spawn")
    if SECOND is not None:
        try: SECOND.tick(now)
        except Exception as e_: ctx.inc("sc_exc"); (ctx.stats.get("sc_exc", 0) <= 3) and ctx.log(f"SECONDCORE tick failed {e_!r}")
    if NAV is not None:   # s8t371 NAVLESS: Coral Sea runs with no walking map (review: these threw every tick)
        NAV.new_tick()  # v45a: one new lane field per loop
        try: NAV.sides_tick([(j_, b_["x"], b_["z"], b_.get("terr") is None or b_.get("y") is None or b_["y"] - b_["terr"] < SIDE_AGL or (NAV._k(b_["x"], b_["z"]) in NAV.deck)) for j_, b_ in ctx.bots.items() if b_.get("kind") == 2 and b_.get("x") is not None])   # v59z224
        except Exception as e_: NAV.side_hint = {}; ctx.inc("sides_exc"); (ctx.stats.get("sides_exc", 0) <= 3) and ctx.log(f"SIDES tick failed {e_!r}")
        if NAV.fgy:   # s8t498 FENCES: men in the half of a cell that belongs to the ground on the other side of a trench wall
            try: NAV.fence_tick([(b_["x"], b_["z"], NAV.foot_y(b_)) for b_ in ctx.bots.values() if b_.get("kind") == 2 and b_.get("x") is not None], ctx.inc)
            except Exception as e_: NAV.lowk = {}; ctx.inc("fence_exc"); (ctx.stats.get("fence_exc", 0) <= 3) and ctx.log(f"FENCES tick failed {e_!r}")
        try: legsight.hints(NAV, _gun_hfn(), [(b_["x"], b_["z"], b_.get("y")) for b_ in ctx.bots.values() if b_.get("kind") == 2 and b_.get("x") is not None and b_.get("veh") in (None, "0x00000000", "0")], ctx.inc)   # s8t493 LIPSIDE
        except Exception as e_: ctx.inc("lipside_exc"); (ctx.stats.get("lipside_exc", 0) <= 3) and ctx.log(f"LIPSIDE failed {e_!r}")
        try:   # s8t498 BANKOUT (rules at brainlib/bankout.py)
            if getattr(ctx, "bankout", None) is None: ctx.bankout = bankout.BankOut(ctx, NAV, _gun_hfn())
            if ctx.bankout.marks: ctx.bankout.hints([(j_, b_["x"], b_["z"], b_.get("y")) for j_, b_ in ctx.bots.items() if b_.get("kind") == 2 and b_.get("x") is not None and b_.get("veh") in (None, "0x00000000", "0")], now)
        except Exception as e_: ctx.inc("bankout_exc"); (ctx.stats.get("bankout_exc", 0) <= 3) and ctx.log(f"BANKOUT failed {e_!r}")
        NAV.clean_tick(log=ctx.log)   # v58z: fields carried by links that became bad this round, rebuilt in 3 ms slices
        if getattr(NAV, "fields_ver", 0) != _fields_ver[0]:   # v59z209: point fields rebuilt from the live grid (a door / gate opened) -> NO WAY marks are stale
            _fields_ver[0] = NAV.fields_ver; n_nw_ = len(obj_noway); obj_noway.clear(); ctx.inc("obj_noway_cleared", n_nw_)
    _mk("post_navfield")
    try: blast.tick(now)   # v59z98: health of the soldiers that stood near a shell burst
    except Exception: ctx.inc("blast_exc")
    if threat is not None:   # v49o: one slice of the team threat fields; v49q: timed (threat_us / threat_ticks in PEEKDBG)
        t_th = time.perf_counter(); threat.tick(now); ctx.inc("threat_us", int((time.perf_counter() - t_th) * 1e6)); ctx.inc("threat_ticks")
    if killz is not None:   # v59z214
        t_th = time.perf_counter()
        try: killz.tick(now)
        except Exception as e_:
            ctx.inc("kz_exc")
            if ctx.rn("kz_exc") <= 3: ctx.log(f"KILLZONE tick exception {e_!r}")
        ctx.inc("kz_us", int((time.perf_counter() - t_th) * 1e6))
    if appr is not None:   # v59z226: expected approaches (every approach.APP_TICK_S)
        t_th = time.perf_counter()
        try: appr.tick(now)
        except Exception as e_:
            ctx.inc("defc_exc")
            if ctx.rn("defc_exc") <= 3: ctx.log(f"DEFAPP tick exception {e_!r}")
        ctx.inc("defc_us", int((time.perf_counter() - t_th) * 1e6))
    _mk("post_threat")
    nav3d.new_tick(now)   # v47a: one navigation scan per loop; v59m: + stale scan-job drop
    if GOTO3D and not ctx.__dict__.get("goto_picked") and now - ctx.__dict__.setdefault("goto_t0", now) > 3.0 and now - ctx.__dict__.get("goto_try", 0) > 2.0:
        ctx.goto_try = now; goto_pick(now)   # v47b/v47m: retry every 2 s until n bots were used
    if survey is not None:   # v59z69
        try:
            survey.tick(now)
            if now - survey_t[0] > SURVEY_SAVE_S: survey_t[0] = now; survey.save()
        except Exception as e: ctx.inc("survey_exc"); (ctx.log(f"SURVEY exception {e!r}") if ctx.stats.get("survey_exc", 0) <= 3 else None)
    try: human_jump_tick(now)   # v51d
    except Exception as e: ctx.inc("hjump_exc"); (ctx.log(f"HJUMP exception {e!r}") if ctx.stats.get("hjump_exc", 0) <= 3 else None)
    try: persons_jump_tick(now)   # s8t370 HJUMPALL
    except Exception as e: ctx.inc("hjumpall_exc"); (ctx.log(f"HJUMPALL exception {e!r}") if ctx.stats.get("hjumpall_exc", 0) <= 3 else None)
    _mk("post_nav3d_survey")
    if CREW_ON and VEH_ON:
        try: crew.plan_slice()   # v59z179: the vehicle route search slice (was the end of crew.tick)
        except Exception as e:
            ctx.inc("crew_exc")
            if ctx.rn("crew_exc") <= 3: ctx.log(f"CREW plan slice exception {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-700:])
    _mk("post_vplan")
    # s8t339: the vehicle / emplacement learner (seat time, shots, sessions), the failure ledger's silent-gunner check, the circuit breaker
    # (each once a second inside; the breaker reads the *_exc counters of the others)
    if failaudit is not None:   # second review: the freeze intervals the ledger's reach-failure filter needs - outside the breaker-wrapped tick
        try: failaudit.frz_tick(now)
        except Exception as e:
            ctx.inc("fa_frz_exc")
            if ctx.rn("fa_frz_exc") <= 3: ctx.log(f"FAILAUDIT freeze bookkeeping exception {e!r}")
    for nm_, ob_, c_ in (("VEHLEARN", vlearn, "vl_exc"), ("VEHAUDIT", vaudit, "va_exc"), ("FAILAUDIT", failaudit, "fa_exc"), ("BREAKER", breaker39, "brk_exc")):
        if ob_ is None: continue
        try: ob_.tick(now)
        except Exception as e:
            ctx.inc(c_)
            if ctx.rn(c_) <= 3: ctx.log(f"{nm_} tick exception {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])

# v59z193 SLOWCALL (s8t284 sim Market Garden 600 s, SLOW lines with sections: 10 stalls were ONE bot's turn of 0.2-0.5 s (bot18 6x), 9 the
# vehicle route slice (post_vplan 0.23-0.45 s), 8 the bookkeeping block (post_books_spawn 0.13-0.23 s); the profile showed no hot spot): one
# call of a wrapped planner function over SLOWCALL_S -> 'SLOWCALL <name> <ms> bot <i>' (first SLOWCALL_LOG) + counter slowcall_<name>.
# Switch slowcall.txt (default on); the wrapper costs one perf_counter pair per call.
SLOWCALL_S, SLOWCALL_LOG = 0.1, 80
# SLOWPROF: after a slow call of one of these, its next calls (the same bot for the per-bot steps) run under cProfile until one is slow again ->
# 'SLOWPROF <name> <ms>: <function:line cumulative ms> ...' (the BF42AI functions with the most time; at most SLOWPROF_N per name)
SLOWPROF = {"objective_step": True, "commander.tick": False, "hunt_step": True, "swim_step": True}; SLOWPROF_N = 6; _SP = {}
if not _flag("slowprof", False): SLOWPROF = {}   # s8t284: a profiled call runs 2-3x slower (adds stalls) - switch slowprof.txt / slowprof = 1 only to hunt a stall
def _slowprof_dump(prof_, label, d_):
    import pstats
    st_ = pstats.Stats(prof_).stats; rows_ = []
    for (fn_, ln_, nm_), (cc_, nc_, tt_, ct_, cl_) in st_.items():
        if "BF42AI" in fn_ and nm_ not in ("w_",): rows_.append((ct_, f"{os.path.basename(fn_)[:-3]}.{nm_}:{ln_}"))
    rows_.sort(reverse=True)
    ctx.log(f"SLOWPROF {label} {1000 * d_:.0f} ms: " + " ".join(f"{n_} {1000 * c_:.0f}" for c_, n_ in rows_[:10]))
def _slowcall_wrap(owner, name, label):
    f_ = getattr(owner, name, None)
    if f_ is None or getattr(f_, "_slowcall", False): return False
    per_bot_ = SLOWPROF.get(label)
    def w_(*a, **k):
        key_ = a[0] if per_bot_ and a else None; prof_ = None
        if label in _SP and _SP[label] == key_ and ctx.stats.get("slowprof_" + label, 0) < SLOWPROF_N:
            try:
                import cProfile; prof_ = cProfile.Profile(); prof_.enable()
            except Exception: prof_ = None   # another profiler is active (profile = 1, or a nested wrapped call)
        t_ = time.perf_counter()
        try: return f_(*a, **k)
        finally:
            d_ = time.perf_counter() - t_
            if prof_ is not None: prof_.disable()
            if d_ > SLOWCALL_S:
                ctx.inc("slowcall_" + label)
                if ctx.rn("slowcall_log") < SLOWCALL_LOG: ctx.inc("slowcall_log"); ctx.log(f"SLOWCALL {label} {1000 * d_:.0f} ms bot {getattr(ctx, 'cur_bot', None)}")
                if prof_ is not None: ctx.inc("slowprof_" + label); _SP.pop(label, None); _slowprof_dump(prof_, label, d_)
                elif per_bot_ is not None and label not in _SP: _SP[label] = key_
    w_._slowcall = True; setattr(owner, name, w_); return True
if _flag("slowcall", True):
    _sc_n = 0
    for _o, _n, _lb in ((NAV, "astar_xz", "nav.astar_xz"), (NAV, "astar_step", "nav.astar_step"), (NAV, "path_to", "nav.path_to"), (NAV, "coarse_field", "nav.coarse_field"),
                        (NAV, "nearest_land", "nav.nearest_land"), (NAV, "dist", "nav.dist"), (lanes, "choose", "lanes.choose"), (commander, "tick", "commander.tick"),
                        (spawnsel, "tick", "spawnsel.tick"), (kitsel, "tick", "kitsel.tick"), (scorecard, "tick", "scorecard.tick"), (roundsum, "tick", "roundsum.tick"),
                        (crew, "plan_slice", "crew.plan_slice"), (threat, "tick", "threat.tick"), (mover, "step", "mover.step"), (fighter, "start", "fighter.start"),
                        (fighter, "update", "fighter.update"), (perc, "pick", "perc.pick"),
                        # s8t285 (USER Anzio 'bots seemed slow to react'; FACT [V bf42brain.log 23:50:21-24]: 13 loops in a row of 0.26 s in section
                        # pre_gunners = gun_tick, while crew_us / gun_us (crew.step / gunner.step) took LESS than usual; 23:54:08-31 pre_books 0.62 s every
                        # 2 s): every call gun_tick and the pre_books line make
                        (crew, "step", "crew.step"), (crew, "handles", "crew.handles"), (crew, "native_seat", "crew.native_seat"), (crew, "native_tick", "crew.native_tick"),
                        (gunner, "step", "gunner.step"), (gunner, "drop", "gunner.drop"), (getattr(crew, "solo", None), "check_back", "solo.check_back"),
                        (weapons, "prefetch", "weapons.prefetch"), (items, "refresh", "items.refresh"), (items, "flush", "items.flush"), (hits, "tick", "hits.tick"),
                        (rounds, "tick", "rounds.tick"), (dodge, "tick", "dodge.tick"), (health, "tick", "health.tick"), (ab, "tick", "ab.tick"),
                        (human, "tick", "human.tick"), (poses, "tick", "poses.tick"), (ctx, "flush_pose", "ctx.flush_pose")):
        if _o is not None: _sc_n += _slowcall_wrap(_o, _n, _lb)
    try:
        from brainlib.vnav import VNav as _VN; _sc_n += _slowcall_wrap(_VN, "step", "vnav.step"); _sc_n += _slowcall_wrap(_VN, "nearest_open", "vnav.nearest_open")
        from brainlib.navgraph import NavGraph as _NG; _sc_n += _slowcall_wrap(_NG, "astar", "navgraph.astar"); _sc_n += _slowcall_wrap(_NG, "to_exit", "navgraph.to_exit")
    except Exception as e_: ctx.log(f"SLOWCALL class wrap failed {e_!r}")
    for _n in ("objective_step", "swim_step", "hunt_step", "gun_tick", "veh_gunner", "vg_leave_check", "wfall_step", "climb_pass", "yield_pass",
               "space_still_pass", "flush_pending"):   # module functions: callers look the name up at call time (s8t285: + the gun_tick / pre_passes ones)
        if _n in globals(): _sc_n += _slowcall_wrap(sys.modules[__name__], _n, _n)
    ctx.log(f"SLOWCALL on: {_sc_n} functions timed, a call over {SLOWCALL_S:.2f} s is logged")

def tick(now):
    _TS[0] = time.perf_counter(); obj_stepped.clear(); _TL.clear(); _BT.clear()
    cps.tick(now)   # v43a: live CP ownership poll
    if getattr(crew, "naval", None) is not None and crew.naval.sub is not None:   # v59z60
        try: crew.naval.sub.tick(now)
        except Exception as e_: ctx.inc("sub_tick_exc"); (ctx.stats.get("sub_tick_exc", 0) <= 3) and ctx.log(f"SUB tick failed {e_!r}")
    if shipresv is not None:   # v59z230: refresh the pilots-only ship spawn groups
        try: shipresv.tick(now)
        except Exception as e_: ctx.inc("shipresv_tick_exc"); (ctx.stats.get("shipresv_tick_exc", 0) <= 3) and ctx.log(f"SHIPRESV tick failed {e_!r}")
    ctx.loop_n = ctx.__dict__.get("loop_n", 0) + 1   # v52n: loop counter (one hunt A* per loop, vehicles.py)
    _mk("pre_cps_sub")
    try: ngun_tick(now)
    except Exception as e: ctx.inc("ngun_exc"); (ctx.log(f"NGUN exception {e!r}") if ctx.stats.get("ngun_exc", 0) <= 3 else None)
    if GUNNER_ON and GUNUSE_ON and not MGTEST:
        try: gunuse.tick(now, ab.controlled, ctx.plan, NAV.cps if NAV is not None else {})   # s8t371 NAVLESS
        except Exception as e: ctx.inc("gunuse_exc"); (ctx.log(f"GUNUSE exception {e!r}") if ctx.stats.get("gunuse_exc", 0) <= 3 else None)
    _mk("pre_ngun_gunuse")
    try: seat_exit_tick(now)   # v51b
    except Exception as e: ctx.inc("seat_exit_exc"); (ctx.log(f"SEATEXIT exception {e!r}") if ctx.stats.get("seat_exit_exc", 0) <= 3 else None)
    if CREW_ON and VEH_ON:
        try: crew.tick(now)   # v53: seat bookkeeping, exits (v59z179: the vehicle route slice runs in tick_post)
        except Exception as e:
            ctx.inc("crew_exc")
            if ctx.rn("crew_exc") <= 3: import traceback; ctx.log(f"CREW tick exception {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-700:])   # v59z114: with the place
    _mk("pre_crew")
    if GUNNER_ON:
        try: gun_tick(now)
        except Exception as e: ctx.inc("gun_exc"); (ctx.log(f"GUNNER exception {e!r}") if ctx.stats.get("gun_exc", 0) <= 3 else None)
    _mk("pre_gunners")
    try:                               # v49z test modes must never stop the tick (t98a: one ValueError per loop froze every bot)
        if MGTEST: mg_tick(now)
        if JUMPPROBE: jump_tick(now)
    except Exception as e: ctx.inc("probe_exc"); (ctx.log(f"PROBE exception {e!r}") if ctx.stats.get("probe_exc", 0) <= 3 else None)
    if SENSE3D and not ctx.__dict__.get("s3d_surveyed"): ctx.s3d_surveyed = True; s3d_survey(s3d)   # v46b one-time survey
    if SENSE3D:     # v46a: one 3D scan per loop for a bot high above the terrain (logging only)
        j = s3d.due(now)
        if j is not None: s3d.scan(j, ctx.bots[j], now)
    health.hot = {p.get("tk") for p in ctx.plan.values() if p.get("state") == "FIGHT" and isinstance(p.get("tk"), int)} | {b.get("tb") for b in ctx.bots.values() if isinstance(b.get("tb"), int)} | (getattr(getattr(getattr(getattr(crew, "naval", None), "air", None), "blearn", None), "hot", None) or set())   # v37c; s8t441: men out of bounds
    plan, bots = ctx.plan, ctx.bots; planned = 0; climb_pass(now); yield_pass(now); space_still_pass(now); flush_pending(now); ctx.flush_pose(now); _mk("pre_passes")
    weapons.prefetch(now); items.refresh(now); items.flush(now); hits.tick(now); rounds.tick(now); dodge.tick(now); health.tick(now); ab.tick(now); human.tick(now); poses.tick(now); _mk("pre_books")
    perc.tick(now); fighter.reload_sweep(now); _mk("pre_perc")
    tv0 = time.time(); perc.vision(now, ab.controlled); tv1 = time.time(); ctx.inc("t_vision_ms", int(1000 * (tv1 - tv0))); _mk("vision")   # v36s timing
    if VEH_ON:   # v52: vehicle list + vehicle sight / engine noise (timed: veh_us)
        t_vh = time.perf_counter()
        try:
            import brainlib.perception as _pm
            veh.tick(now); veh.senses(now, ab.controlled, bots, hits.team.get, getattr(_pm, "VIS_VEH_M", _pm.VIS_M), _pm.FOV_DEG)   # v58y: vehicles keep the view distance
            if ENG_ON: veh.mine_senses(now, ab.controlled, bots, hits.team.get)   # v52b: game mine / pack list + spotting
            vfight.diag(now, bots, ab.controlled)   # v52m: VFDIAG lines for AT soldiers
        except Exception as e: ctx.inc("veh_exc"); (ctx.log(f"VEH exception {e!r}") if ctx.stats.get("veh_exc", 0) <= 3 else None)
        ctx.inc("veh_us", int((time.perf_counter() - t_vh) * 1e6))
    _mk("veh_senses")
    for i in [i for i in plan if i not in bots or bots[i]["kind"] != 2]:     # bot left the infantry list (dead? vehicle?)
        if now - plan[i].setdefault("gone", now) > 2.0:
            ctx.log(f"bot{i} {plan[i]['state']} dropped: not in infantry list for 2 s (dead or in vehicle - unverified)")
            ctx.inc("gone"); release(i); plan.pop(i)
    # v59z178 PLAN OF A DEAD SOLDIER (FACT [V 23:57 Mimoyecques log]: bot55 VANISH at (854.5,926.3) in VCOVER 23:57:06, back 2 s later as a new
    # soldier on a deck 530 m away (spawn wave) - the 2 s rule above never fired, 'DECK bot55 VCOVER ... 541 m walk toward (855,926)' until the
    # VCOVER timeout, and those 20 s went into its hiding budget -> a false 'VCOVER push'. Not every short gap is a death: bot25 left the list
    # 23:50:38 and fought on at the same spot with 10 hp): a plan is dropped when the bot comes back as another soldier object (the v47h goto-test
    # rule) or, after a gap, more than RESPAWN_JUMP_M from where it left [D]
    for i in list(plan):
        b_ = bots.get(i)
        if b_ is None or b_["kind"] != 2: continue
        g_ = plan[i].pop("gone", None); w_ = plan_who.get(i)
        if w_ is None: continue
        s_ = b_.get("sol"); j_ = math.hypot(b_["x"] - w_[1], b_["z"] - w_[2])
        if (s_ is not None and w_[0] is not None and s_ != w_[0]) or (g_ is not None and j_ > RESPAWN_JUMP_M):
            ctx.inc("plan_respawn_drop")
            if ctx.rn("plan_respawn_drop") <= 40: ctx.log(f"bot{i} {plan[i].get('state')} dropped: back as a new soldier (soldier {w_[0]} -> {s_}, {j_:.0f} m from where it was{f', gone {now - g_:.1f} s' if g_ is not None else ''})")
            release(i); plan.pop(i, None)
    lo_all_ = ctx.__dict__.setdefault("last_open", {}) if (LASTOPEN_ALL and NAV is not None) else None
    for i, b_ in bots.items():
        if b_["kind"] == 2:
            pw_ = plan_who.get(i)
            if lo_all_ is not None and pw_ is not None and pw_[0] is not None and b_.get("sol") is not None and pw_[0] != b_.get("sol"): lo_all_.pop(i, None)   # review s8t336: a new soldier does not inherit the dead man's cell
            plan_who[i] = (b_.get("sol"), b_["x"], b_["z"])
            if lo_all_ is not None and b_.get("terr") is not None and b_["y"] - b_["terr"] < RES_AGL and b_.get("veh") in (None, "0x00000000", "0") \
                    and not NAV.swimming(b_["x"], b_["z"], b_.get("y")):   # s8t336 (rule at LASTOPEN_ALL); review: a swimmer's wet cell is no walk target
                kb_ = NAV._k(b_["x"], b_["z"])
                if kb_ is not None and not NAV.grid[kb_]: lo_all_[i] = kb_
    for i in list(medic.wh):   # s8t367 medwalk (rule at brainlib/medic.py MED_WALK_ON): walking self-heals first - the OBJ step later in the tick carries the Fire
        b_ = bots.get(i)
        if b_ is None or b_["kind"] != 2 or not ab.controlled(i): medic.wh.pop(i, None); ctx.__dict__.setdefault("fire_ovl", {}).pop(i, None); continue
        try: medic.walk_tick(i, b_, now)
        except Exception as e_:
            medic.wh.pop(i, None); ctx.__dict__.setdefault("fire_ovl", {}).pop(i, None); ctx.inc("medwalk_exc")
            if ctx.rn("medwalk_exc") <= 3: ctx.log(f"MEDWALK exception bot{i}: {e_!r}")
    # v36m (user 22:37): brain-side deaths come in bursts of 8-10 within seconds with no recorded hit -> log where they were and how close
    # to each other (last tick's positions) when controlled soldiers leave the infantry list
    cur = {i: (b["x"], b["z"]) for i, b in bots.items() if b["kind"] == 2 and ab.controlled(i)}
    for i, (x, z) in last_pos.items():
        if i not in cur and not (i in bots and bots[i]["kind"] == 2):
            nn = min((math.hypot(x - x2, z - z2) for j, (x2, z2) in last_pos.items() if j != i), default=-1.0)
            n5 = sum(1 for j, (x2, z2) in last_pos.items() if j != i and math.hypot(x - x2, z - z2) <= 5.0)
            vanish.append((now, i)); ctx.inc("vanish")
            if vlearn is not None and (plan.get(i) or {}).get("state") != "BOARD" \
                    and not (i in bots and (bots[i]["kind"] == 1 or bots[i].get("veh") not in (None, "0x00000000", "0"))):   # s8t339: kill credit to the gun / vehicle that killed him (a man who got in is no death)
                try: vlearn.death(i, x, z, now)
                except Exception as e:   # second review: its own counter (the breaker turns off vlearn.death, not the tick)
                    ctx.inc("vl_death_exc")
                    if ctx.rn("vl_death_exc") <= 3: ctx.log(f"VEHLEARN death exception {e!r}")
            if hits.team.get(i) in (1, 2) and not (i in bots and bots[i]["kind"] == 1) and (plan.get(i) or {}).get("state") != "BOARD":   # v59z207: lost on foot (LR_DEATH_*)
                if killz is not None: killz.note(hits.team.get(i), x, z, now); lane_mem.pop(i, None)   # v59z214
                if deathwhy is not None:
                    try: deathwhy.note(i, hits.team.get(i), x, z, now, (plan.get(i) or {}).get("state"))
                    except Exception as e_: ctx.inc("deathwhy_exc"); (ctx.log(f"DEATHWHY exception {e_!r}") if ctx.rn("deathwhy_exc") <= 3 else None)
                if appr is not None:   # v59z226: where the man who killed him stood -> the expected approach of the own points round him (approach.loss)
                    try: appr.loss(hits.team.get(i), x, z, i, now)
                    except Exception: ctx.inc("defc_loss_exc")
                if SPLASH_ON:   # s8t327 review: a man lost inside a crewed enemy splash gun's arc marks a splash threat (the hit rows carry no shell damage)
                    try: _splash_loss(hits.team.get(i), x, z, now)
                    except Exception: ctx.inc("splash_loss_exc")
                if crew.killers is not None and hits.team.get(i) in (1, 2):   # s8t507 COUNTERBAT (killers.py)
                    try: crew.killers.lost(hits.team.get(i), x, z, now)
                    except Exception as e_: ctx.inc("killer_lost_exc"); (ctx.log(f"COUNTERBAT exception {e_!r}") if ctx.rn("killer_lost_exc") <= 3 else None)
                lr_deaths.setdefault(hits.team.get(i), []).append((now, x, z)); lr_deaths[hits.team.get(i)][:] = [q for q in lr_deaths[hits.team.get(i)] if now - q[0] < LR_DEATH_S]
            ctx.log(f"VANISH bot{i} at ({x:.1f},{z:.1f}) nearest teammate {nn:.1f} m, teammates within 5 m: {n5}, state {(plan.get(i) or {}).get('state')}")
    while vanish and now - vanish[0][0] > 3.0: vanish.pop(0)
    if len(vanish) >= 3 and now - last_burst[0] > 3.0:
        last_burst[0] = now; ctx.inc("bursts_death"); ctx.log(f"BURST {len(vanish)} brain soldiers gone within 3 s: {[v[1] for v in vanish]}")
    last_pos.clear(); last_pos.update(cur)
    def _prio(item):                                     # v36r: bots that SEE an enemy now are planned first, nearest sighting first
        i, b = item; sv = perc.seen.get(i)
        if not sv or now - sv[1] > 1.0: return (1, 0.0)
        o = perc._obj(sv[0]); return (0, math.hypot(o["x"] - b["x"], o["z"] - b["z"]) if o else 0.0)
    _sc = {}
    for _b in bots.values():
        if _b["kind"] == 2: _sc[_b.get("sol")] = _sc.get(_b.get("sol"), 0) + 1
    dup_sol = {k for k, n in _sc.items() if n > 1}
    order_ = sorted(((_prio(it_), it_) for it_ in bots.items()), key=lambda q_: q_[0]); n_see_ = sum(1 for q_ in order_ if q_[0][0] == 0)
    if swim_pend and NAV is not None: _swim_pend_sweep(now)   # v59z225: candidate real exits SWIM_REAL_S old (CONFIRMED REAL EXITS)
    _mk("pre_loop_prep"); _bp_ = None
    for k_, (_p_, (i, b)) in enumerate(order_):
        _bt_ = time.perf_counter()   # v59z193 _BT: the previous bot's turn (its loop body, whatever 'continue' ended it)
        if _bp_ is not None: _BT.append((_bt_ - _bp_[1], _bp_[0], _bp_[2]))
        _bp_ = (i, _bt_, (plan.get(i) or {}).get("state"))
        if k_ == n_see_ and n_see_: ctx.inc("t_react_us", int(1e6 * (time.time() - now))); ctx.inc("t_react_n")   # v59z179: every bot that sees an enemy has its orders
        ctx.cur_bot = i   # v49d: a bot whose step raises is quarantined (main loop) instead of aborting every tick for everyone
        qt_ = ctx.__dict__.get("quarantine", {}).get(i)
        if qt_ and now < qt_: continue
        if k_ == 0 and NAV is not None and link_rec: link_tick(now)   # v59z220
        ba_ = bld_active.get(i)   # v49l: a building walk whose plan was replaced (fight, window, hunt ...) -> log how it ended
        if ba_ is not None:
            pc_ = plan.get(i)
            if pc_ is not ba_[2] or not pc_.get("bld"):
                bld_active.pop(i, None); why_ = (pc_ or {}).get("state", "none") if pc_ is not ba_[2] else "done"
                if why_ != "done":
                    if CLIMB_KEEP and (why_ not in ("none", "OBJ", "OBJHOLD") or math.hypot(b["x"] - ba_[3], b["z"] - ba_[4]) >= LINK_LOOP_M):   # v59z220: cut short by something else, or well under way - no loop at the door
                        rc_ = bld_recent.get((i, ba_[0]))
                        if rc_ and abs(rc_[-1] - ba_[1]) < 0.5: rc_.pop(); ctx.inc("bld_cut_noloop")
                    ctx.inc("bld_replaced_" + str(why_)); ctx.inc("bldlog")
                    if ctx.rn("bldlog") <= 80: ctx.log(f"BLD bot{i} link {ba_[0]} ended by plan {why_} after {now - ba_[1]:.1f} s")
        sv_r = perc.seen.get(i)   # v49h REACTION METRIC: a new sighting (other enemy, or the same after > REACT_GAP_S unseen) -> time until the gun
        o_r = perc._obj(sv_r[0]) if sv_r is not None and now - sv_r[1] < 0.3 and b["kind"] == 2 else None   # yaw is within REACT_DEG of that enemy
        if o_r is not None:   # v49i: the SEEN enemy's live position (t96w: b['t'] often another target -> only 10 samples)
            rk_ = react.get(i)
            if rk_ is None or rk_[0] != sv_r[0] or now - rk_[3] > REACT_GAP_S: react[i] = rk_ = [sv_r[0], now, False, now]
            rk_[3] = now
            if not rk_[2] and abs(wrap(math.degrees(math.atan2(o_r["x"] - b["x"], o_r["z"] - b["z"])) - aim_hd(b))) < REACT_DEG:
                rk_[2] = True; dt_ = now - rk_[1]; ctx.inc("react_n"); ctx.inc("react_ms", int(dt_ * 1000))
                ctx.inc("react_" + ("a250" if dt_ < 0.25 else "a500" if dt_ < 0.5 else "a1000" if dt_ < 1.0 else "a2000" if dt_ < 2.0 else "aslow"))
        if b["kind"] != 2: continue
        if not ab.controlled(i):                         # v31: native-AI team (or unknown team) in an A/B run
            if i in plan: release(i); plan.pop(i, None)
            continue
        if b.get("sol") in dup_sol or (b.get("owned") is not None and b.get("pose") == -1 and b.get("seated") == -1):
            # v41d FACT (snapshot 16:30): bot1+bot2 and bot5+bot6 shared one soldier object each, frozen positions, pose -1 (body unreadable):
            # DLL relinkAll keeps a stale soldier when the perception back-link fails. Such a bot's position is not its own -> no plan.
            if i in plan: release(i); plan.pop(i, None)
            ctx.inc("unlinked_dup" if b.get("sol") in dup_sol else "unlinked_nobody"); continue
        if b.get("bseat") == 1 or i in mg_gun or veh_gunner(i, b):   # v49z (DLL v98): a bot the brain put into a gun - only the gunner code drives it; v51a + vehicle MG seats
            if i in plan: plan.pop(i, None)
            continue
        if crew.naval is not None and getattr(crew.naval, "air", None) is not None:   # v59z136: a soldier falling from high up (air spawn on a transport) -> parachute
            try: crew.naval.air.fall_check(i, b, now)
            except Exception as e_: ctx.inc("para_fall_exc"); (ctx.stats.get("para_fall_exc", 0) <= 3) and ctx.log(f"PARAFALL exception {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-400:])
        if crew.naval is not None and getattr(crew.naval, "air", None) is not None and i in crew.naval.air.para:   # v59z11: falling after a bail-out (parachute '9')
            try:
                if crew.naval.air.para_step(i, b, now): continue
            except Exception as e_: ctx.inc("para_exc"); (ctx.stats.get("para_exc", 0) <= 5) and ctx.log(f"PARA exception {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-500:])
        so_ = getattr(crew, "solo", None) if (CREW_ON and VEH_ON) else None
        if so_ is not None and i in so_.jobs:   # v59z180: on foot between two seats of its vehicle (one-man crew seat switch)
            try:
                if so_.step(i, b, now): continue
            except Exception as e_: so_.jobs.pop(i, None); ctx.inc("soloswap_exc"); (ctx.stats["soloswap_exc"] <= 3) and ctx.log(f"SOLOSWAP exception bot{i} {e_!r}")
        if crew.naval is not None and getattr(crew.naval, "seatswap", None) is not None and i in crew.naval.seatswap.jobs:   # v59z49: out of the driver seat for the player
            try:
                if crew.naval.seatswap.step(i, b, now): continue
            except Exception as e_: ctx.inc("seatswap_exc"); crew.naval.seatswap.jobs.pop(i, None); (ctx.stats.get("seatswap_exc", 0) <= 5) and ctx.log(f"SEATSWAP exception {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-500:])
        if crew.naval is not None and getattr(crew.naval, "ferry", None) is not None and i in crew.naval.ferry.exiting:   # v59z14: out of a beached boat over its ramp
            try:
                if crew.naval.ferry.exit_step(i, b, now): continue
            except Exception as e_: ctx.inc("lcexit_exc"); (ctx.stats.get("lcexit_exc", 0) <= 5) and ctx.log(f"LCEXIT exception {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-500:])
        if crew.naval is not None and getattr(crew.naval, "lt", None):   # v59z5 ladder test (ladtest.txt): only the test drives its bots
            try:
                if crew.naval.ladtest_step(i, b, now): continue
            except Exception as e_: ctx.inc("ladtest_exc"); (ctx.stats.get("ladtest_exc", 0) <= 5) and ctx.log(f"LADTEST exception {e_!r} " + __import__("traceback").format_exc().replace(chr(10), " | ")[-500:])
        if not (crew.naval is not None and crew.naval.on_ship(b)):   # v59r: a bot hanging on a land ladder climbs off it first (ships: naval.py)
            try:
                # v59z173 (USER 22:58 quick test: 'a bot was trying to use a ladder (allied scout) but could not figure it out ... it should be easy for
                # the AI'. FACTS [V bf42brain.log 22:54]: bot7 (US_Scout) 'GUNUSE ... takes gun 9 at (915,558)' = the Browning on the guardtow_m1
                # platform (entry y 66.1, rear point 0.45 m from the ladder at (915.0,555.1), ladder 55.3..66.3); the walk led it into the ladder,
                # 'LLADDER bot7 ... hanging at floor 56.3 -> DOWN' twice - lladders.step got no goal height (always DOWN), then 'gives up gun 9
                # after 17 s - final approach timeout'): a gun walker's goal is its gun's entry height -> UP when above the ladder top (the
                # module's own rule: W + look up, the user's method [s8t21 CAL]); the climb restarts the walker's final-approach clock
                gw_ = gunuse.walk.get(i) if gunuse is not None else None
                if lladders.step(i, b, now, goal_y=(gw_["inf"]["entry"][1] if gw_ and gw_.get("inf") and gw_["inf"].get("entry") else None)):
                    if gw_ is not None and gw_.get("tf") is not None: gw_["tf"] = now; ctx.inc("gunuse_ladder_ticks")
                    # v59z191 (USER 2026-11-25: 'the sim shows bots walking to the tower's MG getting stuck at the foot of the ladder ... lets address
                    # that now'; the sim got land ladders). FACT [V sim scenario ladder_down, fakedll LADCMD trace]: a man on the guardtow_m1 platform
                    # with an OBJ plan got 'ctl 0 1.000 400 0 1.00' (top walk: turn to the ladder) and then 'ctl 0 0 1000' in the same tick from the
                    # end-of-tick obj_stale_drive sweep (the ladder module never refreshes mover.lastdrv) -> heading frozen 105 deg off the ladder, the
                    # top walk never pressed W, 'not on the ladder after 8 s' (also run 1: STILL 20 s on the platform); a planless man would get the
                    # own_fallback sweep the same way: a bot the ladder module drove this tick is skipped by both sweeps
                    obj_stepped.add(i)
                    continue
            except Exception as e_: ctx.inc("lladder_exc"); lladders.drop(i); (ctx.stats.get("lladder_exc", 0) <= 3) and ctx.log(f"LLADDER exception {e_!r}")
        elif b.get("seated") != 1:   # v59z: a bot on a SHIP ladder without a BOARD plan finishes the ladder move (s8t31: 10 s hanging at the top of Shokaku #12)
            try:
                if crew.naval.ladder_guard(i, b, now): continue
            except Exception as e_: ctx.inc("ladder_guard_exc"); (ctx.stats.get("ladder_guard_exc", 0) <= 3) and ctx.log(f"LADDER guard exception {e_!r}")
        if not (crew.naval is not None and crew.naval.on_ship(b)):   # v59v: a bot on a bridge deck (any state but OBJ / building walks) walks off it first
            try:
                if deck_guard(i, b, now): continue
            except Exception as e_: ctx.inc("deck_exc"); deck_st.pop(i, None); (ctx.stats.get("deck_exc", 0) <= 3) and ctx.log(f"DECK exception {e_!r}")
        if i in climb:   # v58n climb test: only the test drives this bot
            try: climb_step(i, b, now)
            except Exception as e:
                ctx.inc("v58_exc"); climb.pop(i, None)
                if ctx.stats["v58_exc"] <= 5: import traceback; ctx.log(f"V58 CLIMB exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
            continue
        if nav3d.mkway and i in nav3d.mkway:   # v59z207: stepping aside for team-mates in a building (nav3d.py MW_ON) - before any plan
            try:
                if nav3d.mkway_step(i, b, now): obj_stepped.add(i); continue
            except Exception as e_: nav3d.mkway.pop(i, None); ctx.inc("mkway_exc"); (ctx.stats["mkway_exc"] <= 3) and ctx.log(f"MKWAY exception bot{i} {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-500:])
        if i in gunuse.walk:   # v50b: walking to a gun (own scratch plan, no fights unless an enemy is seen within 15 m)
            try:
                if gunuse.step(i, b, now): continue
            except Exception as e: ctx.inc("gunuse_exc"); gunuse.walk.pop(i, None); (ctx.log(f"GUNUSE step exception {e!r}") if ctx.stats.get("gunuse_exc", 0) <= 3 else None)
        if MGTEST and i in goto_bots and not goto_bots[i].get("done") and hits.team.get(i) in (1, 2):   # v50a test mode (t99a: the test bot
            objective_step(i, b, plan.get(i), now); continue                                                 # fought at the CP and died 4x, never walked)
        if b.get("seated") == 1 and i not in ctx.__dict__.get("seated", {}): ctx.__dict__.setdefault("seated", {})[i] = [now, now]; ctx.inc("seated"); ctx.log(f"SEATED bot{i} (state field) - brain lets go")   # v40v
        st = ctx.__dict__.get("seated", {}).get(i)        # v40t (a15 bot5: lower-body anim 479 = template Lb_SitInVehicle id, aflags 2,
        if st:                                            # 2.9 m above ground beside vehicle bot15, thr 1, not moving) -> seated in a vehicle:
            if i in plan and (plan[i] or {}).get("state") == "STEAL" and _flag("stealreach", True) and i not in vfight.stolen: vfight.stolen[i] = plan[i].get("root"); ctx.inc("steal_entered"); ctx.log(f"STEAL bot{i} IN {(veh.v.get(plan[i].get('root')) or {}).get('name')}")   # s8t506: this line came before steal_step could book it (9 of 9)
            if i in plan: release(i); plan.pop(i, None); ctx.inc("seated_drop")   # DESIGN: hand it to the native AI while seated
            if now - st[1] > 3.0: st[1] = now; ctx.send(f"botrep {i}"); mover.stuck_rep.add(i)   # re-check; move._botrep clears it
            continue
        pl_y = plan.get(i)
        if pl_y and pl_y.get("state") == "MOVE" and pl_y.get("yield_"):   # v58: out of a vehicle's way, a short wait at the side, then back to the plan;
            g = pl_y["target"]                                          # v58b: before the fight code (s7t24: 1128 yields, 5 arrived, 0 timed out - dropped)
            if pl_y.get("arr") is not None or math.hypot(g[0] - b["x"], g[1] - b["z"]) < 1.0:
                if pl_y.get("arr") is None: pl_y["arr"] = now; ctx.send(f"ctl {i} 0 0 {CTL_MS}"); mv_stop(i); ctx.inc("veh_yield_arrived")
                if now - pl_y["arr"] > YIELD_WAIT_S: plan.pop(i, None)
            elif mover.step(i, b, pl_y, now): pl_y["arr"] = now; ctx.inc("veh_yield_arrived")
            continue
        if DODGE_ON and not (NAV is not None and getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b.get("y"))):
            # v59z77 GRENADE DODGE (dodge.py): a grenade predicted to go off within DANGER_M -> drop the plan and run until it has gone off
            try:
                pl_d = plan.get(i)
                if pl_d and pl_d.get("state") == "DODGE":
                    if dodge.step(i, b, pl_d, now): continue
                    kp_ = pl_d.get("keep")   # s8t509 SHELLDODGE: on with what he was doing
                    if kp_: mv_stop(i); plan[i] = kp_; ctx.inc("shell_back"); continue
                    release(i); plan.pop(i, None)
                elif not (pl_d and pl_d.get("state") in _dgm.KEEP_STATES):
                    th_d = dodge.threat(i, b, now)
                    if th_d is not None:
                        st_d = pl_d.get("state") if pl_d else "idle"
                        if st_d in ("REPAIR", "VEXP", "MINE", "DISARM"): engineer._end(i, pl_d, now, "grenade near", cool=2.0)
                        fighter.stand(i); plan[i] = dodge.start(i, b, th_d, now, st_d)
                        if th_d.get("shell") and st_d in _dgm.SH_BACK: plan[i]["keep"] = pl_d
                        continue
            except Exception as e:
                ctx.inc("dodge_exc"); plan.pop(i, None)
                if ctx.stats["dodge_exc"] <= 5: import traceback; ctx.log(f"DODGE exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
        if piercap is not None and b.get("veh") in (None, "0x00000000", "0"):   # s8t460 PIERCAP: a capture hold under a pier deck (before the swim logic: he may swim to his spot)
            try:
                if piercap.step(i, b, plan.get(i), now): obj_stepped.add(i); continue
            except Exception as e_:
                ctx.inc("piercap_exc"); piercap.hold.pop(i, None)
                if ctx.stats["piercap_exc"] <= 3: import traceback; ctx.log(f"PIERCAP exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
        if NAV is not None and getattr(NAV, "water", None) is not None and NAV.swimming(b["x"], b["z"], b.get("y")):   # v58b: swimming overrides fights; v58d wet mask +height
            psw_ = pocket is not None and pocket.swum(i, b, now)   # v59z219; s8t494 POOLSWIM: True = his way out of a dead end goes on through the water
            swim_seen[i] = (now, b["x"], b["z"])   # v59z186: the next dry tick near here = a real exit (Nav.note_exit)
            if swim_pend.pop(i, None) is not None: ctx.inc("swim_exit_false")   # v59z225: back in the water before SWIM_REAL_S - it was no way out (CONFIRMED REAL EXITS)
            if psw_: obj_stepped.add(i); continue
            try: swim_step(i, b, plan.get(i), now)
            except Exception as e:
                ctx.inc("v58_exc")
                if ctx.stats["v58_exc"] <= 5: import traceback; ctx.log(f"V58 SWIM exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
            continue
        ss_ = swim_seen.pop(i, None) if NAV is not None else None
        if ss_ is not None and now - ss_[0] < 1.5 and math.hypot(b["x"] - ss_[1], b["z"] - ss_[2]) < 6.0:   # v59z186: out of the water here -> a real exit
            swim_pend[i] = (now, b["x"], b["z"], b.get("sol"))   # v59z225: a candidate - _swim_pend_sweep books it SWIM_REAL_S later if he is still out (CONFIRMED REAL EXITS)
        pl_sx = plan.get(i)
        if pl_sx and pl_sx.get("swim_exit"):
            # v59z95 (FACT [V sim trace of ctx.plan, Market Garden: 60 of 60 dropped swim-exit plans were popped by objective_step from the
            # 'no threat' branch below] + [V s8t163: haz_swim_exit 308, swim_exit_stall 331]: on the first tick on a dry cell the swimmer's exit
            # plan was thrown away, the objective route led back into the water and hazards.py made the next exit plan): out of the water
            # the walk to the exit target is finished first - until arrival, an enemy in sight, or SWIM_ASHORE_S [D]
            if pl_sx.get("sx_via") and math.hypot(pl_sx["sx_climb"][0] - b["x"], pl_sx["sx_climb"][1] - b["z"]) <= SWIM_CLIMB_R + SWIM_APPROACH_M + 1.0:   # v59z225: out of the water on the
                pl_sx["target"] = pl_sx["sx_climb"]; pl_sx["sx_via"] = False; ctx.inc("swim_climb_dry")   # climb before the approach point - up it, not back into the water (CLIMB POINTS)
            sv_x = perc.seen.get(i); dx_ = math.hypot(pl_sx["target"][0] - b["x"], pl_sx["target"][1] - b["z"])
            if (sv_x is not None and now - sv_x[1] < 1.5) or dx_ < 1.0 or now - pl_sx.setdefault("dry_t", now) > SWIM_ASHORE_S:
                release(i); plan.pop(i, None); ctx.inc("swim_exit_done")
            else:
                try: mover.step(i, b, pl_sx, now); ctx.inc("swim_exit_ashore"); continue
                except Exception as e:
                    ctx.inc("v58_exc"); plan.pop(i, None)
        # v36g target choice (run 21:56 BLOCKDBG: 150/150 blocked fire rays were at NATIVE threats (tb None), median 58 m, 138 hit objects of
        # vt 0x8F6400 between; 142 of 173 fights had started on a perceived enemy -> the native threat replaced the fight's target on the next
        # tick). Order (DESIGN): own sighting < 1 s > the fight's own target while still known > native threat / closer enemy > team memory.
        if not USE_NATIVE_THREAT and b.get("tb") is None and b["t"] is not None: b["t"] = None; ctx.inc("native_threat_dropped")   # v36k
        pl0 = plan.get(i); sv = perc.seen.get(i); tk = pl0.get("tk") if pl0 and pl0.get("state") == "FIGHT" else None
        if tk is None and UF_FIRE and pl0 and pl0.get("state") == "FSEARCH": tk = (getattr(fighter, "tk_pending", None) or {}).get(i)   # s8t333 review [0]: the coming fight's target
        if tk is None: tk = movekeep.target(ctx, fighter, pl0, i)   # s8t498 MOVEKEEP: the same on the walk to the firing spot
        if pl0 and pl0.get("state") == "FIGHT" and pl0.get("tk") is not None and b.get("tb") is None: b["tb"] = pl0["tk"]   # v36y: current = fight target
        tb_restored = b.get("tb") is None and last_tb.get(i) is not None
        if tb_restored: b["tb"] = last_tb[i]             # v36y: S packets give fresh dicts - remember the choice
        own = perc.pick(i, b, now)                       # v36y: stable choice (keep current unless another is clearly closer)
        if own is None and tb_restored: b["tb"] = None    # only a hint for pick(), never a target by itself
        if own is not None:
            if b.get("tb") != own[3]: ctx.inc("tgt_own_sight")
            b["t"] = own[:3]; b["tb"] = own[3]
        elif tk is not None and perc.known(i, tk, now):
            o = perc._obj(tk); b["t"] = (o["x"], o["y"], o["z"]); b["tb"] = tk; ctx.inc("tgt_keep")
        elif tk is not None and fighter.sus_keep(i, b, tk, now): pass   # s8t449 VEGFIRE (rules at perception.VEGFIRE_ON): his believed spot in foliage
        elif tk is not None and FAR_KEEP and _far_keep(i, b, tk, now): pass   # s8t334: a return fight's far shooter at his last reported spot
        elif tk is not None and movekeep.last_spot(ctx, perc, pl0, i, b, tk, now): pass   # s8t498 MOVEKEEP: at his last reported spot
        elif b["t"] is None:                             # v34: no native threat -> nearest enemy the TEAM heard/saw (perception.py)
            st = perc.synth(i, b, now)
            if st: b["t"] = st[:3]; b["tb"] = st[3]; ctx.inc("synth_threat_ticks")
        else:                                            # v36d: a clearly closer enemy (own eyes / fresh team report) beats the current threat
            st = perc.nearer(i, b, now)
            if st:
                b["t"] = st[:3]; b["tb"] = st[3]; ctx.inc("switch_nearer")
                if st[3] == "H": ctx.inc("switch_human")
        if isinstance(b.get("tb"), int) and health.dead(b["tb"]):   # v37c (user 01:23): never keep a dead enemy as the target
            ctx.inc("tgt_dead_dropped")
            if ctx.rn("tgt_dead_dropped") <= 20: ctx.log(f"bot{i} target bot{b['tb']} is dead (health 0) - dropped")
            b["t"] = None; b["tb"] = None
        if (b.get("t") is not None and (b.get("tb") is None or isinstance(b.get("tb"), tuple)) and _air_at(*b["t"])) or (b.get("tb") is not None and perc._air(b["tb"])):
            ctx.inc("tgt_air_dropped"); b["t"] = None; b["tb"] = None   # v59z143: a native threat at a plane / a plane's crew (a fight's kept key)
        tbi = b.get("tb")   # v40g (audit a2 13:24:04: five team-1 bots fought bot3 = their own team): never keep a teammate as the target
        if isinstance(tbi, int) and hits.team.get(tbi) is not None and hits.team.get(tbi) == hits.team.get(i):
            ctx.inc("tgt_mate_dropped")
            if ctx.rn("tgt_mate_dropped") <= 20: ctx.log(f"bot{i} target bot{tbi} is on its own team {hits.team.get(i)} - dropped")
            b["t"] = None; b["tb"] = None
            perc.mem.get(hits.team.get(i), {}).pop(tbi, None)   # the team's enemy memory no longer lists its own member
        # v59z127 TARGET ONLY WHAT YOU CAN ENGAGE (USER 2026-11-17: 'bots shouldn't be tracking bots that they can't engage. They should make note of the
        # sighting, but they should only be targeting bots that they can actively engage, and targeting priority should be made to bots that are a bigger
        # threat (usually that means a closer range)'. FACT [V code]: an enemy beyond the held weapon's maximum range stayed b['t'] / b['tb'] - the bot then
        # ran the cover / hold path against it (cover_jobs -> HOLD 'hidden' / MOVE to cover) instead of its objective): beyond fighter.in_range the target is
        # dropped - the reach of ANY firearm it carries (fighter.can_engage; the hand can hold a pistol for a moment); the sighting stays in the team
        # memory (perception.mem) for the others and for later [D]
        if ENGAGE_ONLY and b.get("t") is not None and b.get("tb") is not None and not fighter.can_engage(i, b):
            ctx.inc("tgt_out_of_range")
            if ctx.stats["tgt_out_of_range"] <= 40 or ctx.stats["tgt_out_of_range"] % 500 == 0:
                ctx.log(f"TGTRANGE bot{i} target {b['tb']} at {math.dist((b['x'], b['y'], b['z']), b['t']):.0f} m is beyond the reach of every weapon it carries ({weapons.reach_m(i):.0f} m) - not targeted, sighting kept (#{ctx.stats['tgt_out_of_range']})")
            b["t"] = None; b["tb"] = None
        if b.get("t") is not None and b.get("tb") is not None and b.get("t_adj") != b["t"]:   # v37d: aim/LOS rays at the target's real body height (prone -1.05 m)
            dyp = poses.dy(b["tb"]) if POSE_ON else 0.0
            if dyp: b["t"] = (b["t"][0], b["t"][1] + dyp, b["t"][2]); ctx.inc("tgt_pose_adj")
            b["t_adj"] = b["t"]   # same S-packet dict next tick: never adjust twice
        last_tb[i] = b.get("tb")                         # v36y
        if human.pos and ab.controlled(i) and now - human_log.get(i, 0) > 2.0:   # v36d diagnostics: brain bot near the human
            import math as _m
            dh = _m.hypot(human.pos[0] - b["x"], human.pos[2] - b["z"])
            if dh <= 15.0 and ctx.rn("humannear") < 300 and hits.team.get(i) not in (None, getattr(human, "team", None)):   # s8t51: ENEMY bots only (s8t50: the 80 lines went to teammates on the carrier at the start; the knifed bot that never fired left no trace)
                human_log[i] = now; ctx.inc("humannear"); pl0 = plan.get(i) or {}; sv = perc.seen.get(i)
                off = abs(((_m.degrees(_m.atan2(human.pos[0] - b["x"], human.pos[2] - b["z"])) - b["hd"]) + 180) % 360 - 180)
                ctx.log(f"HUMANNEAR bot{i} d={dh:.1f} m off={off:.0f} deg state={pl0.get('state')} vis={pl0.get('vis')} tb={b.get('tb')} "
                        f"t={'-' if not b.get('t') else '%.0f,%.0f' % (b['t'][0], b['t'][2])} ownSeen={sv[0] if sv else None}@{(now - sv[1]) if sv else -1:.1f}s "
                        f"teamMem={'H' in perc.mem.get(perc._team(i) or 0, {})} seat {b.get('bseat')}/{b.get('veh')} gun {b.get('gun') is not None} gunner {i in gunner.st} crew {i in crew.bs if CREW_ON else '-'} fire {b.get('fire', '-')} item {b.get('item', '-')}")
        pl = plan.get(i)
        md_ = ctx.__dict__.get("mv_drive", {})
        if _mvmod.mv_over(md_, i, pl, now):   # s8t490: not the order of this very tick (rule in move.py)
            ctx.send(f"mv {i} 0 0 0 0"); md_.pop(i, None); ctx.inc("mv_drive_stop")   # v41t: travel ended -> stop the vector drive
        sv_h = perc.seen.get(i); sees_enemy = sv_h is not None and now - sv_h[1] < 1.5   # v36r (user 23:04: medic in the MedPack loop again)
        if i in medic.wh and (not sees_enemy or _med_far(i, b, sv_h, now)): medic.keep_pack(i, now)   # s8t498 MEDWALKKEEP (rule in medic.py)
        # s8t334 (ufreach; FACT [V r334 analysis B]: 29 of 117 late under-fire reactions to the user were cancelled by 'sees N' although the TGTRANGE
        # gate had dropped that enemy as beyond the bot's reach (MP40 75 m x15, 90 m x9 vs 101-216 m) - no fight, no cover, the bot walked on upright,
        # e.g. bot36 aborted 19:32:35, dead 19:32:36): only an enemy in sight that it can fight cancels / prevents the under-fire reaction
        sees_fight = sees_enemy if not (UF_REACH and sees_enemy) else (b.get("t") is not None and b.get("tb") is not None and fighter.in_range(i, b))
        try:   # s8t486 DECKRUN: straight across a short bridge, before every reaction that would stop him on it
            if deckrun.DECKRUN_ON and _deckrun_step(i, b, pl, now, sv_h, sees_enemy): continue
        except Exception as e_:
            ctx.inc("deckrun_exc")
            if ctx.stats["deckrun_exc"] <= 3: import traceback; ctx.log(f"DECKRUN exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
        pl = plan.get(i)
        if pl and pl["state"] == "HEAL" and sees_enemy and not _glimpse(i, b, now, sees_fight) and not (_med_far(i, b, sv_h, now) and not ctx.inc("healgo_heal_kept_far")):  # v36r: an enemy in sight ends the heal - fight first (at_hold switches back to the gun); s8t364 medeager: not a far one
            ctx.inc("heal_abort_seen"); ctx.log(f"bot{i} HEAL aborted: sees {sv_h[0]}") if ctx.stats["heal_abort_seen"] <= 20 else None
            plan.pop(i, None); pl = None
        if pl and pl["state"] == "HEAL":                 # v29
            if not medic.update(i, b, pl, now):
                rs = pl.get("resume")
                if rs and b["t"] is not None: fighter.begin(i, now, "back to the fight after healing", rs.get("until") is None, rs.get("poses"))   # v29b
                else: release(i); plan.pop(i, None)
            continue
        near52 = None   # v52m: distance to the enemy soldier this bot saw < 1.5 s ago (VHUNT fight-first rule)
        if sees_enemy:
            o52 = perc._obj(sv_h[0]); near52 = math.hypot(o52["x"] - b["x"], o52["z"] - b["z"]) if o52 else 0.0
        try:   # v59z94: a new hit -> return fire / cover in this tick, from every on-foot state in UF_HIT_STATES
            if hit_react(i, b, pl, now, sees_fight): continue   # s8t334 review: the ufreach rule here too
        except Exception as e_:
            ctx.inc("hit_react_exc")
            if ctx.stats["hit_react_exc"] <= 3: import traceback; ctx.log(f"HITREACT exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
        if not sees_enemy and b.get("seated") != 1 and b.get("veh") in (None, "0x00000000", "0") and not (pl and (pl["state"] in UD_KEEP or pl.get("bld") or pl.get("climb") or pl.get("air"))):   # v59z95: under a deck -> out first
            try:
                if _underdeck_walk(i, b, now): ctx.inc("underdeck_override"); _driven(i); continue   # s8t481 SWEEPSKIP
                if pl and pl["state"] in DE_STATES and _deckedge_step(i, b, now): _driven(i); continue   # s8t454 DECKEDGE; s8t481 SWEEPSKIP
                if (pl is None or pl["state"] in DE_STATES or (LCXLCT_ON and pl["state"] != "BOARD")) and (LCXLCT_ON or not sees_enemy) and _lct_off(i, b, now): _driven(i); continue   # s8t455 LCTWALK; s8t457 LCXLCT: every plan but BOARD, enemy in sight or not (the boat exit watch no longer runs on such a craft)
            except Exception as e_:
                ctx.inc("underdeck_exc")
                if ctx.stats["underdeck_exc"] <= 3: import traceback; ctx.log(f"UNDERDECK exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
        if LCXLCT_ON and sees_enemy and b.get("seated") != 1 and b.get("veh") in (None, "0x00000000", "0") and not (pl and (pl["state"] == "BOARD" or pl.get("climb"))):   # s8t457 LCXLCT: on a landed LCT's deck with an enemy in sight - off it (or into its tank) first
            try:
                if _lct_off(i, b, now): ctx.inc("lctoff_seen"); continue
            except Exception as e_:
                ctx.inc("lctoff_exc")
                if ctx.stats["lctoff_exc"] <= 3: ctx.log(f"LCTOFF exception bot{i}: {e_!r}")
        if pocket is not None and not sees_enemy and b.get("seated") != 1 and b.get("bseat") != 1 and b.get("veh") in (None, "0x00000000", "0") and i not in mg_gun and i not in gunuse.walk and i not in ctx.pending and not (pl and pl.get("state") in ("BOARD", "STEAL", "LCEXIT", "BREACH")):
            try:   # v59z219: ground that leads nowhere on foot -> out by the water (brainlib/pocket.py)
                if pocket.step(i, b, pl, now): obj_stepped.add(i); continue
                rq_ = pocket.noway_req.pop(i, None)
                if rq_ is not None and pl is not None and pl.get("cp") == rq_: obj_noway[(i, rq_)] = now; release(i); plan.pop(i, None); pl = None   # another point for OBJ_NOWAY_S
            except Exception as e_:
                ctx.inc("pocket_exc")
                if ctx.stats["pocket_exc"] <= 5: import traceback; ctx.log(f"POCKET exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
        if breach is not None and GL_ON and b.get("seated") != 1 and b.get("veh") in (None, "0x00000000", "0") and not (pl and (pl["state"] in ("BREACH", "BOARD", "STEAL") or pl.get("bld") or pl.get("climb") or pl.get("air"))):
            try:   # v59z218: standing still in a blown gate's wire, shot at or not -> out
                if _gate_out(i, b, pl, now): continue
            except Exception as e_:
                ctx.inc("gate_out_exc")
                if ctx.stats["gate_out_exc"] <= 3: import traceback; ctx.log(f"GATEOUT exception bot{i}: {e_!r} " + traceback.format_exc().replace(chr(10), ' | ')[-500:])
        if pl and pl["state"] == "BREACH":   # v59z198: Bangalore door breach (brainlib/breach.py) - walk, throw, retreat, check
            r_br = False
            try: r_br = breach is not None and breach.step(i, b, pl, now, sees_enemy, near52)
            except Exception as e:
                ctx.inc("breach_exc"); plan.pop(i, None); ctx.send(f"aim {i} 0 0 0 0")
                if breach is not None: breach.job.pop(pl.get("tk"), None)
                if ctx.__dict__.get("wp_on", {}).pop(i, None) is not None: ctx.send(f"wp {i} 0 0")
                if ctx.stats["breach_exc"] <= 5: import traceback; ctx.log(f"BREACH exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
            if r_br: continue
            pl = plan.get(i)
        if pl and pl["state"] == "STEAL":   # v52q: walk to an abandoned enemy vehicle and press E
            try: vfight.steal_step(i, b, pl, now)
            except Exception as e:
                ctx.inc("v52_exc"); plan.pop(i, None)
                if ctx.stats["v52_exc"] <= 5: import traceback; ctx.log(f"V52 STEAL exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
            continue
        if pl and pl["state"] == "BOARD":   # v53: walking to a vehicle seat (crew.py)
            if sees_enemy and near52 is not None and near52 < 40.0: crew.board_t[i] = now + 5.0; ctx.log(f"BOARD bot{i} aborted: enemy {near52:.0f} m"); ctx.inc("board_abort_seen"); plan.pop(i, None); pl = None   # fight first [D]
            else:
                try: crew.board_step(i, b, pl, now)
                except Exception as e:
                    ctx.inc("crew_exc"); plan.pop(i, None)
                    if ctx.stats["crew_exc"] <= 5: import traceback; ctx.log(f"CREW BOARD exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
                continue
        if pl and pl["state"] == "VHUNT":
            try: vfight.hunt_step(i, b, pl, now, sees_enemy, near52, engineer if ENG_ON else None, gren if GREN_ON else None)
            except Exception as e:
                ctx.inc("v52_exc"); plan.pop(i, None)
                if ctx.stats["v52_exc"] <= 5: import traceback; ctx.log(f"V52 VHUNT exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
            continue
        if pl and pl["state"] == "GFLANK":   # v58: around a towed AT gun to shoot its gunner (vehicles.py)
            try: vfight.gflank_step(i, b, pl, now, sees_enemy, near52, (o52["x"], o52["z"]) if sees_enemy and o52 else None)   # v58g: + seen enemy position
            except Exception as e:
                ctx.inc("v58_exc"); plan.pop(i, None)
                if ctx.stats["v58_exc"] <= 5: import traceback; ctx.log(f"V58 GFLANK exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
            continue
        if pl and pl["state"] in ("VFIGHT", "VCOVER", "REPAIR", "VEXP", "MINE", "DISARM", "HEALGO", "GREN", "SUPPLY", "UNDERFIRE", "DOORGREN", "KITGO"):   # v52 plans (vehicles / engineer / medic seek / grenades); s8t332 KITGO
            try:
                if VEH_ON and veh.v and pl["state"] in _va.ALERT_STATES and vfight.alert(i, b, pl, now):   # s8t494 TANKALERT (brainlib/vehalert.py)
                    st_a = pl["state"]
                    if vfight.decide(i, b, None, now, sees_enemy, engineer if ENG_ON else None, gren if GREN_ON else None): ctx.inc("tankalert_" + st_a.lower()); ctx.log(f"TANKALERT bot{i}: {st_a} -> {(plan.get(i) or {}).get('state')}"); continue
                rep_ok_ = (pl["state"] == "REPAIR" or (ENG_ON and engineer.brave(pl))) and sees_enemy and repair_ok(i, b, near52, now)   # v53l (USER): a repair goes on unless the enemy is near / shooting at us; s8t432: + clearing a mine for a waiting vehicle
                if rep_ok_: ctx.inc("repair_kept_far" if pl["state"] == "REPAIR" else "disarm_kept_far")
                elif pl["state"] == "HEALGO" and sees_enemy and _med_far(i, b, sv_h, now): rep_ok_ = True; ctx.inc("healgo_kept_far")   # s8t364 medeager: the walk to a patient goes on past a far enemy
                amb_ok_ = False
                if pl["state"] == "MINE" and pl.get("amb") and sees_enemy:
                    # v59z63 (USER s8t132 Sherman rampage). FACT [V s8t132 RUNSUM]: 772 MINEAMB on Shermans, mine_end_enemy 783, mine_end_ambush 5 -
                    # every mine ambush ended 'enemy seen' in its first tick: the soldier seen is the ambushed tank's own crew. An ambush goes on unless
                    # the seen enemy is someone else within AMB_ABORT_M [D]
                    av_ = veh.v.get(pl["amb"]); ob_ = ctx.bots.get(sv_h[0]) or {}
                    near_ = ob_.get("x") is not None and math.hypot(ob_["x"] - b["x"], ob_["z"] - b["z"]) < AMB_ABORT_M
                    if (av_ is not None and (sv_h[0] in (av_.get("crew") or []) or sv_h[0] in (av_.get("pcrew") or []))) or not near_: amb_ok_ = True; ctx.inc("mine_amb_kept_seen")
                if pl["state"] in ("REPAIR", "MINE", "DISARM", "HEALGO", "SUPPLY", "UNDERFIRE", "KITGO") and sees_enemy and not rep_ok_ and not amb_ok_ \
                        and (sees_fight or pl["state"] != "UNDERFIRE" or pl.get("air") or ctx.inc("uf_keep_unreachable")) and not _uf_wood_keep(i, b, pl, now, sv_h) and not (pl["state"] in ("REPAIR", "HEALGO", "SUPPLY", "KITGO") and _glimpse(i, b, now, sees_fight)):   # an enemy in sight: fight first (VEXP / VFIGHT / GREN are fights); s8t334 ufreach
                    ctx.inc(f"{pl['state'].lower()}_abort_seen"); ctx.log(f"{pl['state']} bot{i} aborted: sees {sv_h[0]}")
                    if pl["state"] == "UNDERFIRE": ctx.inc("underfire_engage")
                    if pl["state"] == "KITGO" and kitpick is not None: kitpick.cool[i] = now + 20.0
                    uf_why_ = (perc.danger(i, b, now, hits) or pl.get("why") or "") if (UF_FIRE and pl["state"] == "UNDERFIRE" and not pl.get("air")) else None
                    if pl["state"] in ("HEALGO", "SUPPLY", "UNDERFIRE", "KITGO"): release(i); plan.pop(i, None); supply.cool[i] = now + 5.0
                    else:
                        if pl["state"] == "DISARM": ctx.set_pose(i, "stand")
                        engineer._end(i, pl, now, "enemy seen", cool=4.0)
                    pl = None
                    if uf_why_ is not None:   # s8t333 (uffire, rule at return_fire): the fight starts in this tick - the seen target, else the shooter
                        rb_ = (getattr(fighter, "rblock", None) or {}).get(i); rbk_ = bool(rb_) and now < rb_[1]   # review [1]: honour rblock
                        if b.get("t") is not None and b.get("tb") is not None and fighter.in_range(i, b) and not fighter.at_hold(i, b) and not (rbk_ and rb_[0] == b.get("tb")):
                            fighter.start(i, now, "enemy in sight under fire", b); ctx.inc("uf_seen_fight"); continue
                        if return_fire(i, b, None, now, uf_why_, "UNDERFIRE"): continue
                elif pl["state"] == "VEXP" and pl.get("obj") and pl.get("ph") == "approach" and sees_enemy:   # s8t374 review [5]: a long demo walk (OBJDEMO) fights what it sees first
                    ctx.inc("objdemo_abort_seen"); engineer._end(i, pl, now, "enemy seen", cool=4.0); pl = None
                elif pl["state"] == "VEXP" and vfight.danger_near(i, b, now):   # v58w (s7t45: engineer bot47 ran an explosive at the Pak40 while shot at from 44 m and died)
                    ctx.inc("vexp_abort_danger"); engineer._end(i, pl, now, "under fire", cool=6.0); pl = None
                elif pl["state"] in ("VFIGHT", "VCOVER") and sees_enemy and near52 is not None and (near52 < VF_INF_M or (near52 < VF_INF_HIT_M and vf_shot_by(i, b, sv_h[0], now) and not ctx.inc("vfight_abort_inf_shot"))):
                    # v59z116 (USER quick test 2026-11-16, pic 2: a Polish soldier 2 m in front of the player, not reacting. FACT [V log 13:26:06-30]:
                    # bot52 (M35 AT rifle) stood in VFIGHT against a Panzer II 79-98 m away while the player walked up to it - HUMANNEAR d 14.7,
                    # 3.4, 1.6 m, 'tb=H', state VFIGHT; a fight with a vehicle looked at no soldier): an enemy soldier seen within VF_INF_M
                    # ends the vehicle fight - the man in front comes first (fight.at_hold lets an AT weapon fire at him inside 50 m) [D]
                    ctx.inc("vfight_abort_inf"); vfight.end(i, pl, now, f"enemy soldier {sv_h[0]} {near52:.0f} m away - him first", cool=VF_INF_COOL_S); plan.pop(i, None); pl = None
                elif pl["state"] in ("VFIGHT", "VCOVER", "DOORGREN"): vfight.step(i, b, pl, now); continue
                elif pl["state"] == "HEALGO": healgo_step(i, b, pl, now); continue
                elif pl["state"] == "SUPPLY": supply_step(i, b, pl, now); continue
                elif pl["state"] == "KITGO": kitgo_step(i, b, pl, now); continue
                elif pl["state"] == "UNDERFIRE": underfire_step(i, b, pl, now); continue
                elif pl["state"] == "GREN":
                    if not gren.step(i, b, pl, now): plan.pop(i, None)
                    continue
                else: engineer.step(i, b, pl, now); continue
            except Exception as e:
                ctx.inc("v52_exc"); plan.pop(i, None); ctx.send(f"aim {i} 0 0 0 0")
                if ctx.stats["v52_exc"] <= 5: import traceback; ctx.log(f"V52 exception bot{i} {pl.get('state') if pl else None}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
                continue
        if CREW_ON and VEH_ON and veh.v and not sees_enemy and (pl is None or pl["state"] in ("HOLD", "OBJ", "OBJHOLD", "WINHOLD")):   # v53: crew own vehicles
            try:
                if crew.selfrep and crew.selfrep_step(i, b, pl, now): continue   # v59z109
                if (crew.rclear or crew.rclear_home) and ab.controlled(i) and crew.rclear_board(i, b, pl, now): continue   # s8t333: drive an empty blocker off the way / back to his own vehicle
                if ENG_ON and crew.naval is not None and engineer.ship_first(i, b, pl, now): continue   # s8t364 shiprep (brainlib/engineer.py SHIPREP_FRAC): a low own ship's repair before any boarding
                if crew.want_board(i, b, pl, now, ab.controlled): continue
                if ENG_ON and crew.naval is not None and crew.naval.on_ship(b) and engineer.decide(i, b, pl, now, repair_only=True): continue   # v59z28: repair the ship under him first
                if crew.ship_hold(i, b, now): continue   # v59e: on a ship deck with nothing to board -> wait there (never walk overboard)
            except Exception as e:
                ctx.inc("crew_exc")
                if ctx.stats["crew_exc"] <= 5: import traceback; ctx.log(f"CREW want_board exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
        if VEH_ON and veh.v:
            try:
                if vfight.decide(i, b, pl, now, sees_enemy, engineer if ENG_ON else None, gren if GREN_ON else None): continue
                if vfight.hunt(i, b, pl, now, near52): continue   # v52m: AT soldiers go after crewed enemy vehicles their team knows of
            except Exception as e:
                ctx.inc("v52_exc")
                if ctx.stats["v52_exc"] <= 5: import traceback; ctx.log(f"V52 decide exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
        if pl and pl["state"] == "WIN":   # v49b: on the way to a window spot to fight from it
            win_step(i, b, pl, now); continue
        if pl and pl["state"] == "WINHOLD":   # v49e: stays at its window between fights
            win_hold_step(i, b, pl, now); continue
        if DEF_WIN and fighter.spots is not None and b.get("t") is not None and def_window(i, b, pl, now): continue   # v49h: taking fire -> window
        if EARLY_WIN and fighter.spots is not None and not sees_enemy:   # v49o: enemies reported -> window early; v49q: timed (ewin_us)
            t_ew = time.perf_counter(); r_ew = early_window(i, b, pl, now); ctx.inc("ewin_us", int((time.perf_counter() - t_ew) * 1e6))
            if r_ew: continue
        if pl and pl["state"] == "HUNT":   # v48w; v48z: before the 'no threat' branch (t96m: 757 hunts, ~7 ticks each - a flickering threat
            hunt_step(i, b, pl, now); continue   # memory sent the bot to objective_step, which replaced the hunt uncounted, then it re-hunted)
        fight_wanted = pl is not None and (now - pl.get("fw", -1e9) < 5.0 or (pl.get("vis") and now - pl.get("vt", 0) < 1.0))
        # v36r: a bot that sees an enemy fights first (user rule: fight a real threat first, heal from cover) - also when it got no plan yet
        idle52 = pl is None or (pl["state"] in ("HOLD", "OBJ", "OBJHOLD", "WINHOLD") and not fight_wanted)   # v52: medics / engineers also act from travel and holds
        if (pl is None or (pl["state"] == "HOLD" and not fight_wanted) or (MEDSEEK_ON and idle52)) and (not sees_enemy or _med_far(i, b, sv_h, now)) and now - heal_check.get(i, 0) > 1.0:   # v29: medic idle or hidden -> heal?; s8t364 medeager: or the enemy in sight is far
            # v33d (user 19:47: brain medic cycled MedPack <-> MP40 and never fought): no heal while a fight is wanted - fighter.start() parks
            # the bot in HOLD while it switches to a firearm, and the HOLD heal check used to select the MedPack again
            heal_check[i] = now; tg = medic.wants(i, b, now)
            if tg and medic.walking(i):   # s8t367 medwalk: a walking self-heal runs on unless teammates in reach need him (review [6]: they get the HEAL plan next check)
                if list(tg) != [i]: medic.walk_stop(i, now, "teammates to heal")
                tg = None
            if tg and medic.walk_wanted(i, b, pl, tg) and medic.walk_start(i, b, now): tg = None   # s8t367 medwalk: himself only, travelling -> heals on the move (the OBJ step below)
            if tg: medic.start(i, b, tg, now); continue
            if MEDSEEK_ON and not medic.walking(i):   # v52: a hurt teammate within MEDSEEK_M but outside the heal radius -> walk to him
                sk = medic.seek(i, b, now, medic.seek_range(MEDSEEK_M))   # s8t364 medeager: 25 -> 40 m
                by_, ty_ = b.get("y"), (ctx.bots.get(sk[0]) or {}).get("y") if sk else None
                if sk and by_ is not None and ty_ is not None and abs(by_ - ty_) > HEALGO_DY_M and not (NAV is not None and (NAV._k(b["x"], b["z"]) or -1) not in NAV.deck and _same_ground(b, ctx.bots.get(sk[0]))):
                    ctx.inc("healgo_other_level"); sk = None   # v59z219 ([V Mimoyecques 23:54:16-25]: bot47 on the bridge went for a patient under it and fell 10 m to his death)
                if sk:
                    plan[i] = dict(state="HEALGO", tj=sk[0], r=sk[2], t0=now); ctx.inc("healgo_start"); medic.go_note(i, sk[0], now)   # s8t368 HEALWET: retry cool-down
                    if sees_enemy: ctx.inc("healgo_start_far")   # s8t364 medeager
                    if sk[1] > MEDSEEK_M: ctx.inc("healgo_start_reach")   # s8t364 medeager
                    ctx.log(f"HEALGO bot{i} -> hurt teammate bot{sk[0]} {health.hp[sk[0]][0]:.1f}/{health.hp[sk[0]][1]:.0f} at {sk[1]:.1f} m (heal radius {sk[2]:.1f})"); continue
        if fight_mod.OPEN_MOVE_ON and pl is not None and pl["state"] in ("OBJ", "OBJHOLD", "HOLD") and not sees_fight and now - uf_check.get(i, 0) > 0.5 and now >= uf_cool.get(i, 0):   # s8t334 ufreach: sees_fight
            uf_check[i] = now; dg_ = perc.danger(i, b, now, hits)   # v53x: incoming fire while travelling / holding and no enemy in sight -> react
            if dg_ and pl["state"] == "OBJ" and _td496.haste(ctx, hits.team.get(i)) >= 0.2:   # s8t496 HASTE: no stop for a near miss on the way to a point to take
                o9_ = _obj_info(i)
                if o9_ and not o9_["ours"] and _td496.runs_on(ctx, i, hits.team.get(i), dg_, now): dg_ = None
            if dg_ and CLIMB_KEEP and pl.get("bld") and not str(dg_).startswith("hit"): dg_ = None; ctx.inc("bld_uf_skip")   # v59z220: in the stairs the way on is the cover (a hit still counts)
            ad_ = None if dg_ else air_danger(i, b, now)   # s8t51: a plane about to bomb us -> the same cover reaction
            if ad_: dg_ = ad_[0]; ctx.inc("underfire_air")
            if dg_:
                if not ad_ and return_fire(i, b, pl, now, dg_, pl["state"]): continue   # s8t333: a shooter within weapon range -> fight him now (uffire)
                plan[i] = dict(state="UNDERFIRE", t0=now, last_dg=now, why=dg_, threat=(ad_[1] if ad_ else _uf_threat(dg_)), air=bool(ad_)); ctx.inc("underfire_start")
                ctx.log(f"UNDERFIRE bot{i} ({pl['state']}): {dg_} - threat {'at (%.0f,%.0f)' % (plan[i]['threat'][0], plan[i]['threat'][2]) if plan[i]['threat'] else 'position unknown'}"); continue
        if SUPPLY_ON and idle52 and not sees_enemy and now - supply_check.get(i, 0) > 1.0:   # v53w: low health / ammo -> the nearest safe depot
            supply_check[i] = now; sp_ = supply.want(i, b, now)
            if sp_: plan[i] = sp_; continue
        if kitpick is not None and idle52 and not sees_enemy:   # s8t332: a better kit on the ground near an idle bot (brainlib/kitpick.py)
            try:
                kp_ = kitpick.want(i, b, pl, now)
                if kp_: plan[i] = kp_; continue
            except Exception as e:
                ctx.inc("kitgo_exc")
                if ctx.stats["kitgo_exc"] <= 5: import traceback; ctx.log(f"KITPICK want exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
        if ENG_ON and idle52 and (not sees_enemy or repair_ok(i, b, near52, now)):   # v52: repair friendly vehicles, lay mines on enemy vehicle routes
            try:
                if engineer.decide(i, b, pl, now, repair_only=sees_enemy, mines=True): continue   # v53l: with an enemy in sight (far, not shooting at us) only a repair may start
            except Exception as e:
                ctx.inc("v52_exc")
                if ctx.stats["v52_exc"] <= 5: import traceback; ctx.log(f"V52 engineer exception bot{i}: {e!r} " + traceback.format_exc().replace(chr(10), ' | ')[-600:])
        if b["t"] is None:
            if pl and pl.get("win"): win_hold(i, pl["win"], now, "threat gone"); continue   # v49e: a window fighter keeps its window
            if pl and pl["state"] == "FIGHT": ctx.log(f"bot{i} FIGHT end: threat gone (killed or lost - not distinguishable yet)"); ctx.inc("f_gone")
            elif pl and pl["state"] == "FMOVE": ctx.log(f"bot{i} FMOVE end after {now - pl['t0']:.1f} s: threat gone ({pl['why']})"); ctx.inc("fmove_gone")   # v21c: was silent
            if NAV is not None and OBJ_ON:
                # v59z179 HALF RATE FOR QUIET WALKERS (FACTS [V sim 64 bots, results\run300_v179_64_brain.log]: TIMESEC 'bots' 12.6 of 23.5 ms per loop;
                # [V profile prof_v178]: objective_step 19 % of the tick): a bot with no threat and an OBJ / OBJHOLD plan its mover drove in the last
                # OBJ_HALF_FRESH_S is re-planned every 2nd loop (by bot index parity) - the DLL follower keeps walking to its waypoint (WP_MS 700 ms),
                # the OBJ_STALE_S 0.6 s sweep catches a missed drive; bots that see / hear an enemy are planned every loop as before [D]
                if pl is not None and pl.get("state") in ("OBJ", "OBJHOLD") and (ctx.loop_n + i) % 2 == 1 and now - (mover.lastdrv.get(i) or (-1e9,))[0] < OBJ_HALF_FRESH_S:
                    ctx.inc("obj_halfrate_skip"); wpwatch.keep(ctx, i, b, pl, now); continue   # s8t498 HALFKEEP: his follower goes on
                objective_step(i, b, pl, now); continue      # v41: no threat -> the brain travels to the objectives (no native travel)
            if pl: release(i); plan.pop(i, None)
            continue
        # s8t333 (FACT [V Foy log 03:17:30]: 'bot26 ADVANCE advance: 106 m > 71 m (K98); cover 54 m' then 'move target >20 m away (respawned?) - plan
        # dropped', three times in one second - the advance spot search (cover_jobs, advance=True) returns spots beyond the 40 m respawn guard): an
        # advance is kept up to its own spot distance + ADV_KEEP_PAD_M [D]; switch 'advkeep' (0 = 40 m for every advance)
        if pl and pl["state"] not in ("OBJ", "OBJHOLD") and pl.get("target") and ((pl["target"][0]-b["x"])**2 + (pl["target"][1]-b["z"])**2) > ((max(40.0, (pl.get("ad0") or 0.0) + ADV_KEEP_PAD_M) if ADV_KEEP else 40.0) if pl.get("adv") else 20.0) ** 2:   # v36p: advances go up to 30 m
            ctx.log(f"bot{i}: move target >20 m away (respawned?) - plan dropped"); plan.pop(i, None); pl = None
        if pl and pl["state"] == "FIGHT" and pl.get("peek") and pl.get("poses") and pl.get("pose") == pl["poses"][1] \
                and now - heal_check.get(i, 0) > 1.0 and now - medic.last_end.get(i, -1e9) > 8.0 and not sees_enemy:   # v36z4: r34 bot22 started 2 heals while seeing an enemy (aborted at once, 2 weapon swaps)
            #    # v29b urgent heal in the cover phase; v33d: not within 8 s of the last heal (no heal/fight thrash)
            heal_check[i] = now; tg = medic.wants(i, b, now, urgent=True)
            if tg: medic.start(i, b, tg, now, resume=pl); continue
        if pl and pl["state"] == "GREN":                 # v37 grenades (grenade.py)
            if not gren.step(i, b, pl, now): plan.pop(i, None)
            continue
        if GREN_ON and pl and pl["state"] == "FIGHT" and not pl.get("side"):   # v52: also from the cover phase of a fight from cover (gren.exposed)
            gd = gren.want(i, b, pl, now)
            if gd:
                gp = gren.start(i, b, gd[0], now, kind=gd[1])
                if gp: plan[i] = gp; continue   # v52: keep the pose (a crouched bot behind cover lobs from there)
        if CLOSE_PRE and pl and pl["state"] in ("FSEARCH", "FMOVE") and _close_pre(i, b, pl, now): continue   # s8t334: a close enemy in sight first
        if pl and pl["state"] == "FSEARCH":   # v48r: a fight-start search runs in the background (fight.run_pending); stand and wait
            if now - pl["t0"] > 1.6: plan.pop(i, None); ctx.inc("fsearch_stale")
            elif not (FSEARCH_AIM and fighter.face_wait(i, b, pl, now)): ctx.send(f"ctl {i} 0 0 {CTL_MS}")   # s8t335 (fsearchaim, rule at fight.face_wait)
            continue
        if pl and pl["state"] == "FIGHT" and not pl.get("win") and now - adv_chk.get(i, -1e9) > ADV_RECHECK_S and weapons.advance_m(i) is not None:
            adv_chk[i] = now   # v58x: attackers keep closing in while engaging (the move fires controlled bursts - fight.combat_move)
            if not is_defending(i, pl) and want_advance(i, b, pl, now):
                if (plan.get(i) or {}).get("state") == "MOVE": ctx.inc("advance_from_fight"); continue
                adv_chk[i] = now - ADV_RECHECK_S + 0.2; pl = plan.get(i)   # cover search still pending: keep fighting this tick, ask again shortly
        if pl and pl["state"] == "FIGHT":
            wk_ = pl.get("win")
            if util is not None and not wk_ and not util.keep_fight(i, b, pl, now):   # v59z47 scored decisions: ADVANCE beat ENGAGE twice -> move on
                fighter.stand(i); plan.pop(i, None); fighter.__dict__.setdefault("rblock", {})[i] = (b.get("tb"), now + _utilmod.SKIP_S); objective_step(i, b, None, now); continue
            t0_ = pl["t0"]; pl = fighter.update(i, b, pl, now)
            if pl and pl["state"] == "FIGHT": continue
            if wk_: winpose.ended(ctx, fighter.spots, i, wk_, t0_, pl is None and fighter.__dict__.get("lost_at", {}).get(i) == now, now)   # s8t510
            if wk_ and pl is None and (fighter.__dict__.get("rblock", {}).get(i) or (0, 0))[1] == now + fight_mod.RBLOCK_S and winpose.shot(ctx, fighter.spots, i, wk_, now): objective_step(i, b, None, now); continue   # s8t510 WINSHOT
            if wk_ and (pl is None or pl.get("state") == "BREAK"): win_hold(i, wk_, now, "fight ended"); continue   # v49e: back to watching from the window
        rb_ = getattr(fighter, "rblock", {}).get(i)   # v59z45: a target its rounds could not reach (fight.update 'rounds blocked') - keep travelling
        if rb_ and b.get("tb") == rb_[0] and now < rb_[1] and (pl is None or pl["state"] in ("OBJ", "OBJHOLD")):
            ctx.inc("rblock_skip"); objective_step(i, b, pl, now); continue
        if pl and pl["state"] == "HOLD" and pl.get("vis") and now - pl.get("vt", 0) < 0.5 and fighter.in_range(i, b) and not fighter.at_hold(i, b):
            if want_advance(i, b, pl, now): continue   # v36o
            if util is not None and not util.may_start(i, b, now, "visible from cover"): continue   # v59z47
            fighter.start(i, now, "target visible from cover", b,
                          on_done=lambda i=i, b=b, now=now: plan[i]["state"] == "FIGHT" and fighter.engage(i, b, plan[i], now))   # v48q: after the (batched) search
            continue
        if pl and pl["state"] == "FMOVE" and blocked_exit(i, b, now): continue   # v49y: out of a blocked building cell first (FMOVE timer keeps running)
        if pl and pl["state"] == "FMOVE":   # v22b: no timeout while the bot is still closing in (>= 0.3 m per 1 s), up to FMOVE_CAP_S
            if pl.get("blocked"): ctx.log(f"bot{i} FMOVE given up after {now - pl['t0']:.1f} s: STUCK twice ({pl['why']}) - fighting in place"); ctx.inc("fmove_blocked"); fighter.begin(i, now, "firing spot blocked", pl["commit"], None); continue
            if mover.step(i, b, pl, now): ctx.log(f"bot{i} FMOVE arrived after {now - pl['t0']:.1f} s ({pl['why']}), ticks {pl.get('n', 0)} thr {pl.get('nthr', 0)}"); fighter.begin(i, now, "reached firing spot", pl["commit"], pl["poses"]); fighter.engage(i, b, plan[i], now)
            elif now - pl["t0"] > pl.get("tmax", 4.0) and not (pl.get("closing") and now - pl["t0"] < FMOVE_CAP_S): ctx.log(f"bot{i} FMOVE timeout after {now - pl['t0']:.1f} s ({pl['why']}) - fighting in place | dist start {pl.get('d0', -1):.1f} min {pl.get('dmin', -1):.1f} end {pl.get('dlast', -1):.1f} m, ticks {pl.get('n', 0)} thr {pl.get('nthr', 0)}, mean |err| {pl.get('aerr', 0) / max(1, pl.get('n', 0)):.0f} deg, speed {ctx.speed.get(i, -1):.1f}"); ctx.inc("fmove_timeout"); fighter.begin(i, now, "firing spot not reached", pl["commit"], None)
            continue
        # v36j (user 22:03: bots move 5 m, re-check, 5 m ... instead of going straight to cover): a MOVE to cover is no longer re-planned every
        # REPLAN_S; it runs until arrived / STUCK / threat gone, re-planned only after MOVE_REPLAN_S (DESIGN safety cap)
        if pl and pl["state"] == "OBJ" and pl.get("bld"):
            # v49n (USER OK 2026-10-31; t97d: 6 of 12 building walks cancelled by fight searches within ~1 s, mostly on heard / reported enemies):
            # a walk-through is finished unless this bot SEES an enemy within BLD_FIGHT_M (< 1 s); taking fire still goes to def_window above
            sv_b = perc.seen.get(i)
            if not (sv_b is not None and now - sv_b[1] < 1.0 and math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) < BLD_FIGHT_M):
                ctx.inc("bld_keep"); objective_step(i, b, pl, now); continue
            ctx.inc("bld_break_close")
        if pl and pl["state"] in ("OBJ", "OBJHOLD"):   # v41g (a27: 2631 fallback restarts in 90 s - a remembered/heard threat re-planned the
            sv3 = perc.seen.get(i); seen3 = sv3 is not None and now - sv3[1] < 1.0   # objective every REPLAN_S, the planner released it)
            if not seen3 and (math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) > HEARD_ENGAGE_M or _perc_above(i, b)):   # v59z210: or above, unseen
                ctx.inc("obj_keep"); objective_step(i, b, pl, now); continue
        if FLANK_DECIDE and pl and pl["state"] == "OBJ" and pl.get("via") and pl.get("lane") in ("left", "right") and flank_decide(i, b, pl, now) == "flank":
            flank_step(i, b, pl, now); continue   # v48z11: keep flanking, fight on the move
        due = pl is None or pl["state"] == "BREAK" or (pl["state"] not in ("HOLD", "MOVE") and now - pl["t0"] > REPLAN_S) or (pl["state"] == "MOVE" and now - pl["t0"] > MOVE_REPLAN_S) or (pl["state"] == "HOLD" and now - pl["t0"] > HOLD_S) or (pl["state"] == "HOLD" and pl.get("fw") and now - pl["t0"] > 0.3 and not fighter.at_hold(i, b))
        if due and planned < PLAN_PER_LOOP and (pl is None or pl["state"] != "MOVE" or b["lof"] != 0):
            planned += 1
            sv2 = perc.seen.get(i); seen_now = sv2 is not None and sv2[0] == b.get("tb") and now - sv2[1] < 1.0
            if b.get("tb") is not None and not seen_now and (math.dist((b["x"], b["z"]), (b["t"][0], b["t"][2])) > HEARD_ENGAGE_M or _perc_above(i, b)):   # v59z210: or above, unseen
                ctx.inc("heard_far_skip")      # v36m: not seen + far -> no stand-up fight in the open; native AI keeps moving the bot
                # s8t498 PLANKEEP. FACT [V Wake soak 2026-12-22, PEEKDBG counters in lockstep]: 1-2 men lost their task here in every tick, for up to 50 s (10-35 new objective walks a second):
                # the keep rule above asks whether he SEES any enemy, this one whether he sees his TARGET - a man who saw one enemy while his target was another one, only heard and far, fell
                # through the first and lost his plan here, got a new one next tick and never took a step. RULE [D] (switch plankeep): he goes on with his objective / his hold, in the same tick
                if PLANKEEP_ON:
                    if pl and pl["state"] not in ("OBJ", "OBJHOLD"): release(i); plan.pop(i, None); pl = None
                    elif pl: ctx.inc("heard_far_keep")
                    objective_step(i, b, pl, now); continue
                if pl: release(i); plan.pop(i, None)
                continue
            if b.get("tb") is not None and not fighter.at_hold(i, b) and want_advance(i, b, pl, now): continue   # v36o
            pc_ = getattr(fighter, "perc_cool", {}).get(i)
            if b.get("tb") is not None and not seen_now and pc_ and pc_[0] == b.get("tb") and now - pc_[1] < PERC_RETRY_S:
                ctx.inc("perc_cool_skip"); objective_step(i, b, pl, now); continue   # v41r: unseen target a fight just lost -> keep travelling
            brk_ = fight_mod.BREAKCOVER_ON and pl is not None and pl["state"] == "BREAK" and now - pl.get("brk", -1e9) < fight_mod.BREAK_MAX_S   # s8t506 BREAKCOVER (rule in fight.py): the search for cover first
            if brk_: ctx.inc("break_cover_ask")
            if b.get("tb") is not None and not brk_ and fighter.in_range(i, b) and not fighter.at_hold(i, b):
                # v34b: a heard/shared enemy -> go LOOK for it (run 19:52: 5291 perceived-threat ticks but only 57 fights - plan_cover
                # sent the bots to hidden spots AWAY from enemies they had only heard). fighter.start picks a spot whose fire pose SEES the
                # enemy (FMOVE there) or a side-peek wall; with none it faces the enemy in place and fires only if the line of fire is clear.
                if util is not None and not util.may_start(i, b, now, "perceived"): objective_step(i, b, pl, now); continue   # v59z47
                fighter.start(i, now, "perceived enemy (heard / team report)", b); ctx.inc("perc_engage"); continue
            r = cover_jobs.get(i, b, False, now)   # v48t: background job; PENDING = keep the current plan, ask again next tick
            if r is None or r is COVER_PENDING: continue
            exposed, eye_clear, best = r
            if not exposed:
                if not (pl and pl["state"] == "MOVE"):
                    if pl: release(i); plan[i] = dict(state="HOLD", target=None, t0=now, why="hidden")
                    continue
            elif not (pl and pl["state"] == "BREAK") and eye_clear and fighter.in_range(i, b) and not fighter.at_hold(i, b):   # v22: AT weapon vs infantry -> seek cover instead
                if want_advance(i, b, pl, now): continue   # v36o
                if util is not None and not util.may_start(i, b, now, "exposed"): objective_step(i, b, pl, now); continue   # v59z47
                fighter.start(i, now, "exposed, target visible", b); continue
            elif best is None:
                ctx.inc("nocover"); release(i); plan[i] = dict(state="NOCOVER", target=None, t0=now, why="no hidden spot within 12 m"); continue
            else:
                plan[i] = dict(state="MOVE", target=(best[1], best[2]), t0=now, why=f"exposed; cover {best[0]:.0f} m", cpose=best[3] if len(best) > 3 else None)   # v53h cover pose
            pl = plan.get(i)
        if pl and pl["state"] == "MOVE" and pl.get("blocked"):   # v22c
            ctx.log(f"bot{i} MOVE given up: STUCK twice ({pl['why']})"); ctx.inc("move_blocked"); release(i); plan.pop(i, None); continue
        if pl and pl["state"] == "MOVE":
            g = pl["target"]
            if math.hypot(g[0] - b["x"], g[1] - b["z"]) < 1.0 or (not fighter.combat_move(i, b, pl, now, g) and mover.step(i, b, pl, now)):
                cp_ = pl.get("cpose"); release(i); plan[i] = dict(state="HOLD", target=None, t0=now, why="arrived")
                if cp_ == "crouch": ctx.set_pose(i, "crouch"); plan[i]["pose"] = "crouch"; ctx.posed.add(i); ctx.inc("cover_arrive_crouch")   # v53h: hidden only crouched (terrain lip)
        elif pl and pl["state"] in ("HOLD", "NOCOVER"):
            fighter.engage(i, b, pl, now)
    if _bp_ is not None: _BT.append((time.perf_counter() - _bp_[1], _bp_[0], _bp_[2]))
    ctx.cur_bot = None         # v49d: past the per-bot loop
    if n_see_ and n_see_ == len(order_): ctx.inc("t_react_us", int(1e6 * (time.time() - now))); ctx.inc("t_react_n")   # v59z179: every bot saw an enemy
    _mk("bots")
    wo_ = ctx.__dict__.get("wp_on", {})
    if wpwatch.ON: _wpw.tick(now, now, [j_ for j_, t_ in wo_.items() if t_ < now], {j_: t_ for j_, t_ in wo_.items() if t_ >= now})   # s8t498 WPWATCH: census
    for j_ in [j_ for j_, t_ in wo_.items() if t_ < now]:   # v49f: a follower nobody refreshed this tick (fight, hold, release) stops at once
        wo_.pop(j_, None); ctx.send(f"wp {j_} 0 0"); ctx.inc("wp_stop_stale")
    _mk("after_wpstop")
    cover_jobs.run(now)        # v48t: background cover searches, one ray round per tick
    _mk("after_coverjobs")
    fighter.run_pending(now)   # v48r: background fight-start searches, one ray round per tick
    _mk("after_fightpending")
    if OWN and NAV is not None and OBJ_ON:   # v41e (a25 user 16:37 'all AI froze'): every release path assumed the native AI keeps moving
        para_ = getattr(getattr(crew, "naval", None), "air", None); para_ = para_.para if para_ is not None else {}   # v59z186: falling bots belong to para_step (facts there: the sweeps steered them in the air)
        for i, b in bots.items():           # the bot; under own mode there is none -> any owned bot left without a plan travels to objectives
            if b["kind"] != 2 or i in plan or i in ctx.pending or not ab.controlled(i) or b.get("seated") == 1 or b.get("bseat") == 1 or i in mg_gun or i in gunuse.walk or b.get("pose") == -1: continue
            if i in para_: ctx.inc("obj_sweep_skip_para"); continue
            if b.get("sol") in dup_sol or i in ctx.__dict__.get("seated", {}): continue
            if i in obj_stepped: ctx.inc("obj_sweep_skip_done"); continue   # v59z180: already stepped this tick (it dropped its plan there) - no second pick
            ctx.inc("own_fallback"); objective_step(i, b, None, now)
        # v59z180 (FACT [V sim run300_v180_64]: TIMESEC after_objsweep 3.88 ms per loop, obj_stale_drive 56520 in 8579 loops = 6.6 per loop; an OBJ bot
        # whose walk does not go through the mover (bwalk / nav3d / waits) never refreshes lastdrv, so it was stepped again here in the SAME tick): a
        # bot objective_step already ran for in this tick is skipped by both sweeps (obj_sweep_skip_done) [D]
        for i, b in bots.items():   # v41w (b3d1 B3 detail: 18/22 no-move OBJ windows 'nodrive' - an OBJ plan nobody drove for > 1 s:
            pl = plan.get(i)         # the re-plan block 'continue's without a new plan, or PLAN_PER_LOOP ran out) -> keep travelling
            if not pl or pl.get("state") != "OBJ" or b["kind"] != 2 or i in ctx.pending or b.get("seated") == 1: continue
            if i in para_: ctx.inc("obj_sweep_skip_para"); continue   # v59z186
            ld = mover.lastdrv.get(i)
            if i in obj_stepped: ctx.inc("obj_sweep_skip_done"); continue
            if ld is None or now - ld[0] > OBJ_STALE_S: ctx.inc("obj_stale_drive"); objective_step(i, b, pl, now)
    _mk("after_objsweep")
    if IDLE_CROUCH:
        try: idle_pose_pass(now)
        except Exception as e: ctx.inc("idle_exc"); (ctx.log(f"IDLE crouch exception {e!r}") if ctx.stats.get("idle_exc", 0) <= 3 else None)
    _mk("bots_after")
    tf0 = time.time(); ctx.inc("t_plan_ms", int(1000 * (tf0 - tv1)))
    tick_post(now); tq1 = time.time(); ctx.inc("t_post_ms", int(1000 * (tq1 - tf0)))   # v59z179: the work no bot needs this tick (REACTION FIRST)
    fighter.flush(); ctx.ray_flush(RAY_HALF); ctx.ray_gc(now); ctx.log_flush(); ctx.inc("t_flush_ms", int(1000 * (time.time() - tq1)))   # v48r: all async rays of this tick in one send   # v36s; v59z179: + the log, once per loop
    ctx.inc("t_pre_ms", int(1000 * (tv0 - now)))   # v59z14: pre-vision part of the tick (crew / ships / planes / boats run there) - was not in TIMING
    ctx.seg = (tv0 - now, tv1 - tv0, tf0 - tv1, time.time() - tq1)   # v40i: this tick's pre-vision / vision / plan / flush seconds (A6 spikes)
    # v36q diagnostics (user 23:00: a brain-side bot shot at a wall with the enemy in front): controlled soldiers with a fresh own sighting
    # but NO plan after this tick -> why (each condition the planner checks)
    for i, b in bots.items():
        if b["kind"] != 2 or i in plan or not ab.controlled(i) or ctx.stats.get("idlelog", 0) >= 80: continue
        sv = perc.seen.get(i)
        if not sv or now - sv[1] > 1.0 or now - idle_log.get(i, 0) < 2.0: continue
        idle_log[i] = now; ctx.inc("idlelog"); o = perc._obj(sv[0])
        d = math.hypot(o["x"] - b["x"], o["z"] - b["z"]) if o else -1
        ctx.log(f"IDLE bot{i} sees {sv[0]} at {d:.1f} m: t={'set' if b.get('t') else None} tb={b.get('tb')} weapon={weapons.template_of(i)} "
                f"inRange={fighter.in_range(i, b) if b.get('t') else '-'} atHold={fighter.at_hold(i, b) if b.get('t') else '-'} planned={planned} "
                f"pending={i in ctx.pending} heal={i in medic.__dict__.get('active', {})}")

SLOPE_MASK = globals().get("SLOPE_MASK"); SLOPE_SEEN = set()
# s8t506 COUNTERS. FACTS [V Amiens 03:06, scratch pref.py / repcost.py]: the PEEKDBG line was written every 2 s, a third of the whole log, and took 3 ms of a 30 ms loop (458 name beginnings compared for each of 2500 counters); 2050 of
# the 4562 counters in the code, most '..._exc' (a rule that fails) among them, stood in no line at all. RULE [D]: the line comes every PK_S, a name is compared once, '_exc' counters are always shown; every PK_ALL_S the line
# COUNTERS lists the others that are not 0
PK_S, PK_ALL_S = 10.0, 60.0; _PKC = {}; _PKT = {}
def _pk_shown(k, p):
    r = _PKC.get(k)
    if r is None: r = _PKC[k] = k.startswith(p) or k.endswith("_exc")
    return r
def _pk_due(t=None):
    t = time.time() if t is None else t
    if t - _PKT.get("p", 0.0) < PK_S: return False
    _PKT["p"] = t
    if t - _PKT.get("a", t - PK_ALL_S + 2 * PK_S) >= PK_ALL_S: _PKT["a"] = t; ctx.log("COUNTERS " + " ".join(f"{k}={v}" for k, v in sorted(ctx.stats.items()) if v and _PKC.get(k) is False))
    elif "a" not in _PKT: _PKT["a"] = t - PK_ALL_S + 2 * PK_S
    return True
def report(loop_max):
    s = ctx.stats; st = {}
    if SLOPE_MASK is not None:   # v58p (s7t39: no position data showed whether bots walk the opened slopes): on-foot bots on opened cells, every report
        for i_, b_ in ctx.bots.items():
            if b_.get("kind") != 2 or b_.get("x") is None or b_.get("veh") not in (None, "0x00000000", "0"): continue
            k_ = NAV._k(b_["x"], b_["z"])
            if k_ is None or not SLOPE_MASK[k_]: continue
            ctx.inc("slope_on")
            if i_ not in SLOPE_SEEN:
                SLOPE_SEEN.add(i_); ctx.inc("slope_bots")
                if len(SLOPE_SEEN) <= 60: ctx.log(f"SLOPEUSE bot{i_} on an opened slope cell at ({b_['x']:.1f},{b_['z']:.1f}) state {(ctx.plan.get(i_) or {}).get('state')}")
    for v in ctx.plan.values(): st[v["state"]] = st.get(v["state"], 0) + 1
    inf = sum(1 for b in ctx.bots.values() if b["kind"] == 2); thr = sum(1 for b in ctx.bots.values() if b["kind"] == 2 and b["t"])
    ctx.log(ab.summary())
    cv = {k[6:]: v for k, v in ctx.stats.items() if k.startswith("cover_") and k != "cover_far_rejected"}
    if cv: ctx.log("cover blockers (pose_vtable: count) " + " ".join(f"{k}:{v}" for k, v in sorted(cv.items())))
    ctx.log(f"loop max {1000*loop_max:.0f} ms | rays asked {s.get('rayAsk',0)} got {s.get('rayGot',0)} | recverr {s.get('recverr',0)}")
    ctx.log(f"infantry={inf} withThreat={thr} states={st} plans={s.get('plans',0)} rays={s.get('rays',0)} noCover={s.get('nocover',0)} stuck={s.get('stuck',0)}"
            f" | fire pulses={s.get('pulses',0)} reloads={s.get('reloads',0)} vis clear/blocked={s.get('visok',0)}/{s.get('visno',0)}"
            f" | firing spot found/none={s.get('spot_found',0)}/{s.get('spot_none',0)} fmoveTimeout={s.get('fmove_timeout',0)} fmoveGone={s.get('fmove_gone',0)} health known/below50%={len(health.hp)}/{sum(1 for h in health.hp.values() if h[0] < 0.5 * h[1])} hits all/soldier/brainFight/unknownShooter={s.get('hits_all',0)}/{s.get('hits_soldier',0)}/{s.get('hits_brain',0)}/{s.get('hits_unknown_shooter',0)} aimedShots={s.get('aimed_shots',0)} dry={s.get('dry',0)} knife={s.get('knife_select',0)} dryHold={s.get('dry_hold',0)} rushTicks={s.get('rush_ticks',0)} bursts={s.get('bursts',0)} burstPause={s.get('burst_pause',0)} atHold={s.get('at_hold',0)} itemSwitch/press={s.get('item_switch',0)}/{s.get('item_press',0)} kneeBlocked={s.get('knee_blocked',0)} gaveUp move/fmove={s.get('move_blocked',0)}/{s.get('fmove_blocked',0)} tgt soldier/other/err={s.get('tgt_soldier',0)}/{s.get('tgt_other',0)}/{s.get('tgtErr',0)+s.get('tgtStale',0)} spots s/c={s.get('spot_stand_crouch',0)} s/p={s.get('spot_stand_prone',0)} c/p={s.get('spot_crouch_prone',0)}"
            f" coverFarRejected={s.get('cover_far_rejected',0)} crowdedRejected={s.get('crowded_rejected',0)} | fights={s.get('fights',0)} lostSight={s.get('f_lost',0)} brokeOff={s.get('f_break',0)} threatGone={s.get('f_gone',0)} botGone={s.get('gone',0)}"
            f" | strafes={s.get('strafes',0)} sidePeek fights/found/none={s.get('side_fights',0)}/{s.get('peek_found',0)}/{s.get('peek_none',0)} sideTicks fire/cover={s.get('side_fire_ticks',0)}/{s.get('side_cover_ticks',0)} proneTerrainRejected={s.get('prone_terrain_rejected',0)} combatMove ticks/fire={s.get('cmove_ticks',0)}/{s.get('cmove_fire',0)}"
            f" | perception shot/step/seen/vision={s.get('perc_shot',0)}/{s.get('perc_step',0)}/{s.get('perc_seen',0)}/{s.get('perc_vision',0)} visRays/seen={s.get('vis_rays',0)}/{s.get('vis_seen',0)} synthThreatTicks={s.get('synth_threat_ticks',0)} human found/ticks/shots/searches={human.P is not None}/{s.get('human_ticks',0)}/{s.get('human_shots',0)}/{s.get('human_searches',0)} aimHuman={s.get('aim_human',0)} tgt ownSight/keep={s.get('tgt_own_sight',0)}/{s.get('tgt_keep',0)} nativeDropped={s.get('native_threat_dropped',0)} slowFireMovingHold={s.get('slow_fire_moving_hold',0)} danger/calm ticks={s.get('danger_ticks',0)}/{s.get('calm_ticks',0)} coverTry/found={s.get('cover_try_danger',0)}/{s.get('cover_found_danger',0)} advance/noSpot/partial={s.get('advance',0)}/{s.get('advance_nospot',0)}/{s.get('advance_partial',0)} heardFarSkip={s.get('heard_far_skip',0)} vanish/bursts={s.get('vanish',0)}/{s.get('bursts_death',0)} vis ok/no native={s.get('visok_nat',0)}/{s.get('visno_nat',0)} perceived={s.get('visok_perc',0)}/{s.get('visno_perc',0)} switchNearer/human={s.get('switch_nearer',0)}/{s.get('switch_human',0)} percEngage={s.get('perc_engage',0)} shotsMapped/unmapped={s.get('shots_heard_src',0)}/{s.get('shots_unmapped',0)} mem={len(perc.mem[1])}/{len(perc.mem[2])}"
            f" | heal sessions={s.get('heal_sessions',0)} hpGained={s.get('heal_hp',0):.1f} visBodyEnd={s.get('vis_body_end',0)} fireTicks={s.get('heal_fire_ticks',0)} abortHit={s.get('heal_abort_hit',0)} itemUndone={s.get('item_undone',0)} nonFirearmSwitch={s.get('nonfire_switch',0)} medicTemplates={len(medic.tpl)}"
            f" | wake resolved={s.get('wakeResolved',0)} refused={s.get('wakeRefused',0)} noBody={s.get('wakeNoBody',0)}")
    ctx.log("V52 " + " ".join(f"{k}={v}" for k, v in sorted(s.items()) if k.split("_")[0] in ("veh", "vfight", "vcover", "vexp", "repair", "mine", "mines", "disarm", "eng", "healgo", "gren", "gheat", "v52", "vhunt", "rocket", "vfpose", "steal")))   # v52 counters
    ctx.log("V53 " + " ".join(f"{k}={v}" for k, v in sorted(s.items()) if k.split("_")[0] in ("board", "boardseat", "crew", "vmode", "vcal", "gun", "soloswap")))   # v53 crew counters; v59z180: + soloswap
    ctx.log(f"V53F waypoint reused/fresh={getattr(NAV, 'wp_reused', 0)}/{getattr(NAV, 'wp_fresh', 0)} way out of closed ground walked/shut={getattr(NAV, 'wo_n', 0)}/{getattr(NAV, 'wo_shut', 0)} own steps back={getattr(NAV, 'back_n', 0)} coarse fields={len(getattr(NAV, '__dict__', {}).get('_cf', {}))} 1m point fields={len(getattr(NAV, '__dict__', {}).get('_pf', {}))} "
            + " ".join(f"{k}={v}" for k, v in sorted(s.items()) if k.startswith(("lane_cchain", "lane_splice", "lane_join", "lane_via_", "lane_field", "lane_main", "lane_left", "lane_right"))))   # v53f loop options 1 + 3
    ctx.log(f"V58Z navclean fields={getattr(NAV, 'clean_n', 0)} basin_fallback={getattr(NAV, 'basin_n', 0)} startcell={getattr(NAV, 'startcell_n', 0)} tightwp={getattr(NAV, 'tightwp_n', 0)}/{getattr(NAV, 'tightpt_n', 0)} sees_low={getattr(NAV, 'sees_low', 0)} bad_links={len(getattr(NAV, 'link_bad', ()))}")   # v58z
    ctx.log(f"V53H paths built/failed={getattr(NAV, 'path_n', 0)}/{getattr(NAV, 'path_fail', 0)} "
            + " ".join(f"{k}={v}" for k, v in sorted(s.items()) if k.startswith(("bwalk_path", "bwalk_field", "gunuse_path", "idle_", "cover_stand", "cover_crouch", "cover_tcand", "cover_arrive", "hold_terrain", "prone_terrain", "vcal_", "boardseat_got", "boardseat_m", "crew_stuck", "crew_plan", "crew_unstick", "crew_rev", "crew_back", "crew_la_back", "crew_cover", "crew_flank", "crew_tgt", "crew_wait", "crew_escort", "escort_", "pick_at", "crew_face", "crew_drv", "crew_tree", "lane_via_c"))))   # v53h; v53i stuck / plans; v53k
    from brainlib.hits import BANDS                       # v36n: hit distances per team + brain fire pulses per band
    bands = [n for _, n in BANDS]
    nl = max(1, s.get("t_loops", 0))
    ctx.log("SHOTDIST " + " | ".join(f"{bn}: rounds {s.get('sd_' + bn, 0)} pulses {s.get('fn_' + bn, 0)} meanYawErr {s.get('fe_' + bn, 0) / 10 / max(1, s.get('fn_' + bn, 0)):.1f} moving {s.get('fm_' + bn, 0)} notAimed {s.get('fu_' + bn, 0)}" for bn in bands))   # v36z10
    ctx.log(audit.summary())   # v38
    ctx.log(rounds.summary())   # v39
    ctx.log(rounds.dev_summary())   # v59z118
    # v59z119 (FACT [V Iwo sim log + this file]: no summary line printed the rangepose_ / turn_spread_ / advh_ / still_fire / inf_plane_ counters -
    # the v59z118 watch list and the advh_ counters the USER wanted read on 2026-11-15 could not be read from any log)
    ctx.log("FIRECNT " + " ".join(f"{k}={v}" for k, v in sorted(s.items()) if k.startswith(("rangepose_", "turn_spread", "advh_", "advance", "still_fire", "inf_plane", "bursts", "supp_bursts", "cmove_burst", "underfire_", "knife_", "rush_", "at_self", "hit_return", "mag_counted", "uf_", "rclear_", "perc_fire", "fstart_far", "hunt_far", "danger_far", "fsearch_close", "fmove_close", "fstart_timeout", "tgt_keep_retfire", "ray_prio", "ray_low", "ray_stale_low", "ray_unsent", "threat_long", "open_", "wpost_", "calm_strafe", "swim_xmem_", "cover_try", "cover_found", "fstart_close", "fsearch_aim", "press_uncounted", "rocket_gsample", "gun_ind_", "mortar_", "jump_wedge", "jump_stuck", "rescue_", "soloswap_type", "reload_cover", "scan_rescan", "swim_exit_real_refused", "slow_reload", "peek_fail", "person_rows", "human_is_row", "botrep_err", "hits_on_person", "modecheck_", "mode_reload",
                                                                    "selfaudit_", "gunuse_skip_trap", "spawnsel_static_trap", "kitgo_skip_trap", "jump_spot", "freeze_", "kitgo_stuck",
                                                                    "tq_", "kq_", "vl_", "fa_", "lim_", "brk_", "breaker_", "ledger39", "bundle_", "swtrial_", "housekeep_",
                                                                    "gunuse_vgun", "gunuse_skip_vtrial", "gunuse_skip_failaudit", "gunuse_use_explore", "kitgo_skip_failaudit",
                                                                    "kitgo_listener", "gunuse_listener", "crew_rolefill", "vehq_", "kitq_", "radio_", "vlrole_",
                                                                    "gunuse_rearfb", "gunuse_trench_", "crew_arty_noway_", "gunuse_3d", "gunuse_2d_", "crew_goal_flip", "n3d_exit_gun"))))   # s8t342: + GWSTILL / FLIPSTUCK counters   # s8t340: + the rear-blocked / trench / artillery-no-way counters   # s8t339: + the self-audit / vehicle learner counters   # s8t338: + freeze_ / kitgo_stuck   # s8t337: + its counters   # s8t334: + the s8t333 / s8t334 counters; s8t335 / s8t336: + their own
    ctx.log(rounds.rx_summary())   # v41j (DLL v85)
    if _pk_due(): ctx.log("PEEKDBG " + " ".join(f"{k}={v}" for k, v in sorted(ctx.stats.items()) if _pk_shown(k, ("wdog_", "gc_", "known_flyer", "air_runin", "air_speedup", "wp_stale", "wp_stop", "slowstack", "plan_again", "planspin", "bank", "heard_far", "crew_laykeep", "roomexit_", "tankalert_", "hide_", "tankfm_noback", "gun_aa_hold", "crew_arty_base", "stalesteer", "move_tgtswap", "swim_again", "air_hardturn", "eyes_", "kitsel_kr", "lane_vialast", "move_orbit", "move_arrhold", "gun_onunseen", "cmd_laststage", "cmd_truefoes", "cmd_lastneed", "cmd_flankkeep", "killer_", "cmd_settle", "veh_reuse", "air_edgehold", "jump_wedge", "crew_tdfront", "crew_cover_", "bld_linkout", "crew_jeep", "spawntrap", "cmdfront", "cmd_front", "lane_round", "crew_first", "tankpos", "firepos", "apc_stay", "apc_hide", "apc_short", "apc_threat", "apc_escort", "assume_", "lease_", "sc_", "eyes_", "supply_", "haz_", "air_edge_", "border_", "heli_border", "air_border", "swim_link", "para_wayout", "gunspot", "trans_pax_", "ua_wait", "bnd_", "climbcap_", "crew_lanepush", "crew_tdclaim_", "crew_duelhold", "crew_vs_reuse", "crew_arty_solo_", "crew_cover_stale", "crew_owcover_", "crew_apcback_", "crew_tdhold", "crew_slotspot_", "crew_owstand_", "crew_deckoff", "crew_deckalign", "deckrun_", "legsight_", "fmdry_", "lipside_", "lipback", "lipyield", "deck_onward", "deck_route", "hold_rundeck", "crew_gunback", "crew_yield_", "veh_yield", "gun_vfog", "crew_elevquiet", "air_snap", "air_strafe_", "air_unarmed", "para_skip_", "lanebook_", "wheelcall_", "follow_swim", "tx_batches", "board_skip_", "board_onground", "soloswap_way", "soloswap_wheel", "crew_goalopen", "crew_fieldride_", "vdrive_", "esc_", "crew_launch_h", "gv_", "truck_", "board_roof", "apc_support_back", "air_hs_", "air_unarmed", "air_taxi_", "air_taxidb_bad", "drv_", "apc_close", "crew_coax_cool", "pick_heli", "perc_heli", "aim_heli", "air_runway_none", "bld_hot", "heli_lzsep", "gun_mz", "gun_alt", "heli_pad_threat", "heli_safe_home", "spawnsel_gunship", "board_seatpos_learn", "gun_loff_kept", "vis_veg", "gun_fog_skip", "soloswap_wetwheel", "apc_load_wet_go", "deckstall_", "vdrive_overtake", "crew_fm_roll", "vfight_smallveh", "gren_veh_close", "crew_tgt_nest", "crew_tgt_skip_nest", "veh_veg", "gun_arc", "gun_mk", "gun_atk", "gunuse_atk", "lct_", "gun_sus", "f_sus", "f_veg", "veh_sus", "tgt_keep_sus", "rnd_imp_implaus", "gunuse_tower", "gun_heli_ground", "heli_alt", "heli_order_gunner", "gun_mgpost", "gun_shooter", "gun_nest_shooter", "air_ownline", "air_taxi_line_taken", "air_line_skip_drop", "crew_tgt_aim_high", "crew_tgt_crewveh", "crew_crewveh_exc", "crew_arty_off_road", "crew_arty_clear_road", "board_skip_tanknear", "drivemem_", "heli_", "crew_edge", "crew_slip", "crew_face", "crew_lane", "crew_goal_held_lt", "apc_flee", "apc_escort", "vclear_", "crew_stuck", "soloswap_lane", "crew_halt_far", "crew_far_inf", "crew_apc_front", "crew_plan_short", "kz_", "defc_", "crew_cas_", "crew_tilt_", "crew_pitch_stop", "crew_capopp", "tankfm_", "fm_", "sub_", "swim_sub_", "ferry_craft", "ferry_unpin", "ferry_orbit_", "ferry_dodge_", "air_bail_carry", "air_diveprof", "air_fight_", "air_evade_", "air_diveapp", "airwalk_", "crew_fieldride", "raidguard_", "objdemo_", "board_skip_useless", "spawnsel_veh_useless", "crew_vehuse", "objfield_", "steal_", "board_plane_gunner", "crew_plane_held", "crew_planeteam", "air_gunner_", "gunuse_unreach_both", "crew_goalroute", "crew_burnhp", "crew_craftteam", "shiphold_craft_", "lcvp_shipelig", "lcvp_pierelig", "deckpick_", "decklearn_","board_use_sub", "board_ticks_sub", "radio_", "underfire_radio", "coax_imp", "crew_inf_", "crew_coax_watch", "crew_elev_climb", "crew_amph", "crew_jeep_bump", "crew_bound_far", "crew_phull_exc", "crew_road_on", "crew_road_off", "vroads_m", "cmd_", "spawnsel_", "kitsel_", "spawnjob_", "human_hits", "humanveh", "ferry_beach_squad", "ferry_beach_", "pocket_", "ferry_exit_", "own_", "seat_exit", "hjump", "unlinked_", "objpose_", "b3win_", "mvwin_", "obj_", "eye_", "sel_", "seated", "peek_", "air_deck_claim", "craft_level", "craft_driver_stern", "hug_", "advance_hug", "gren_", "tgt_dead", "hp_corpse", "pose_seen", "tgt_pose", "tgt_mate", "f_killed", "team_changes", "item_done", "mag_rounds", "posechg_", "prone_", "posedbg", "pspd_", "dpose_", "dposebad_", "wptr_", "rb_", "t_pump", "fstart_", "fsearch_", "ray_async", "spot_cache", "spot_", "hunt_", "side_", "learn_", "fdec_", "arr_", "bld_", "win_", "wp2d_", "wp_stop", "bwalk_", "defwin_", "ewin_", "blkexit_", "threat_", "react_", "mverr_", "hold_spot", "spot_confirm", "bwalk_", "pose_iv_", "pose_dwell", "pose_crouch", "pose_stand", "pose_prone", "rxsrc_", "poseflip_", "perc_cool", "perc_engage", "f_lost", "mv_drive", "unstick_", "b3kind_", "obj_stale", "lpath_", "fmove_blocked", "move_blocked", "cp_", "obj_pick_", "obj_left_", "hold_", "lane_", "s3d_", "n3d_", "climb_", "ladfree", "goto_", "cover_", "human_chk", "mg_", "jump_", "gun_", "gunuse_", "ngun_", "aim_ngun", "hits_on_gunner", "jump_stuck", "wet_hold", "wet_stall", "wetride", "shore_craft_", "beached_moor", "lcvp_beached", "ferry_shore", "ferry_precheck", "board_in", "board_start", "board_shore", "craft_adopt", "lcvp_shipfill", "ship_dstation",
                                                     "relstrand_", "lcvp_holdstretch", "relsettle_", "crew_elevtilt_", "crew_armhold", "crew_inffar_", "crew_ordseen_", "crew_owkeep", "ferrytest_trip_", "ladfloor_", "board_end_released", "gun_fogcap", "crew_farfall", "crew_fogcap", "cmd_tkpush", "cmd_lastcap", "ladround_", "ladban_", "reldead_", "air_deck_seat", "air_deck_grace", "air_deck_pilot", "air_gunner_free", "crew_bowet", "crew_defhold", "crew_ysign_ship", "kitsel_post", "hitswitch", "pick_shooter", "medmove", "medwalk", "engweave", "crew_flipbrg", "ferry_exit_xjump", "ferry_exit_xroute_wet", "ferry_trap_wallskip", "ferry_trap_wallup", "crew_ysign_ship", "crew_seekfar", "crew_seek_ride", "crew_refuge", "body_", "helisign", "hold_nogo", "swim_net", "learn_", "rescue_", "vfight_nest", "obj_dry", "dry_checks", "crew_boback", "ship_fs_", "crew_ship_counter", "crew_ship_pitchskip", "apc_hitmove", "apc_route", "crew_ysign_bothstuck", "crew_ysign_alt", "crew_ysign_flip", "ship_arc","crew_ysign_hold", "air_runway_spawn_short", "heal_wet_skip", "heal_retry_cool", "heal_player", "healgo_reached_player", "cmd_player_medic", "supply_goal", "supply_nopath", "repair_craft_outside", "lctrap_repair_skip", "stuck_late_log", "soloswap_stay_apc", "soloswap_rowgap_drop", "soloswap_alone_gap", "soloswap_want_apc", "crew_rowmem_exc", "crew_gap_", "gun_kit_", "gun_vmg_", "gun_pitch_out", "gun_rowgap_keep",
                                                     "repair_beach", "deckstall_", "ferry_beachleft", "ferry_beachstop", "board_end_beachleft", "board_skip_deckstall", "selfaudit_nodrive"))))   # s8t369 infantry: + repair_beach_ (s8t368 REPAIRBEACH printed nowhere) / DECKSTALL / BEACHLEFT / BEACHSTOP / NODRIVESTUCK; s8t368 sweep counters; v36z5; v37b + hug/grenade counters; v59z225: + ferry_beach_ / pocket_ / ferry_exit_ (s325: those counters were in no log line); s8t343: + the WETHOLD / shore craft / beached / boarding counters (Stalingrad: no line said why no boat was taken); s8t361: + lcvp_shipfill / ship_dstation (naval SHIPFILL / DSTATION)
    ctx.log(f"TIMING per loop avg ms: pump {s.get('t_pump_ms',0)/nl:.0f} pre {s.get('t_pre_ms',0)/nl:.0f} vision {s.get('t_vision_ms',0)/nl:.0f} plan {s.get('t_plan_ms',0)/nl:.0f} post {s.get('t_post_ms',0)/nl:.0f} flush {s.get('t_flush_ms',0)/nl:.0f} | loops {nl}"
            + f" | react {s.get('t_react_us',0) / 1000.0 / max(1, s.get('t_react_n',0)):.1f} ms (state packet -> last bot that sees an enemy planned, {s.get('t_react_n',0)} loops)"
            + f" | send {s.get('t_tx_us',0) / 1000.0 / max(1, nl):.1f} ms in {s.get('tx_batches',0) / max(1, nl):.0f} packets (wait {1000 * ctx._tw:.1f})")   # v59z14: + pre; v59z179: + post, react
    if TSEC and nl and time.time() - globals().get("_tsec_t", 0.0) >= 60.0:   # v59z179: every tick section, ms per loop (perf_counter, not truncated per loop), once a minute
        globals()["_tsec_t"] = time.time()
        ctx.log("TIMESEC ms/loop: " + " ".join(f"{k} {v * 1000.0 / nl:.2f}" for k, v in sorted(TSEC.items(), key=lambda kv: -kv[1])) + f" | sum {sum(TSEC.values()) * 1000.0 / nl:.1f}")
    sc_ = ctx.__dict__.get("sendc")   # v59z14 SENDSTAT: commands to the DLL by keyword since the last line (s8t43: ~3400 / s; all run on the game's main thread)
    if sc_:
        dt_ = max(1e-3, time.time() - ctx.__dict__.get("sendc_t", time.time() - 1)); tot_ = sum(sc_.values())
        dd_ = s.get("send_dedup", 0); dd0_ = ctx.__dict__.get("sendd0", 0); ctx.sendd0 = dd_   # v59z178: v59z175's send_dedup was counted but printed nowhere (s8t268)
        ctx.log(f"SENDSTAT {tot_ / dt_:.0f} commands/s: " + " ".join(f"{k} {v / dt_:.0f}" for k, v in sorted(sc_.items(), key=lambda kv: -kv[1])[:12]) + f" | not re-sent (send_dedup) {(dd_ - dd0_) / dt_:.0f}/s, {dd_} in all"); ctx.sendc = {}; ctx.sendc_t = time.time()
    ctx.log("HITDIST " + " | ".join(f"{n} m: team1 {s.get(f'hd_t1_{n}',0)} team2 {s.get(f'hd_t2_{n}',0)} brainPulses {s.get(f'fd_{n}',0)}" for n in bands))
    for i, v in list(ctx.plan.items())[:6]:
        b = ctx.bots.get(i)
        if b and v["state"] == "MOVE":
            import math
            gx, gz = v["target"]; he = wrap(math.degrees(math.atan2(gx-b['x'], gz-b['z'])) - b['hd'])
            ctx.log(f"   bot{i} MOVE {math.hypot(gx-b['x'], gz-b['z']):.1f} m to go, heading err {he:+.0f} ({v['why']})")

ctx.send("planrep"); ctx.send(f"nplan {NPLAN}"); ctx.send("auto 0"); ctx.send("wlock " + ab.lock_mode()); ctx.send(f"own {OWN}"); ctx.send(f"adopt {1 if ADOPT else 0}")   # v53n (DLL v102l): bots in seats they entered natively become brain crews; v29d (DLL v66): native AI may not change infantry items; only the brain does
ctx.on("wlock", lambda d: ctx.log(d.strip())); ctx.on("own ", lambda d: ctx.log(d.strip())); ctx.on("adopt", lambda d: ctx.log(d.strip())); ctx.on("aimk", lambda d: ctx.log(d.strip()))
try: ctx.send("aimk " + _sw.raw("aimk").strip())   # v30: optional 'tauY tauP' for the DLL aim controller
except OSError: ctx.send("aimk")
try: ctx.send("losgate " + _sw.raw("losgate").strip())   # v35 (DLL v74): DLL live line-of-fire gate on/off
except OSError: ctx.send("losgate")
ctx.on("losgate", lambda d: ctx.log(d.strip()))
ctx.on("wpk ", lambda d: ctx.log(d.strip()))   # v48d (DLL v91): wp follower 'tau lookMax gateCos' from wpk.txt; no file = DLL defaults (v90c values)
try: ctx.send("wpk " + _sw.raw("wpk").strip())
except OSError: ctx.send("wpk")
try: ctx.send("aimff " + _sw.raw("aimff").strip())   # v38 (DLL v78): aim feed-forward on/off (A/B)
except OSError: ctx.send("aimff")
ctx.on("aimff", lambda d: ctx.log(d.strip()))
try: ctx.send("aimw " + _sw.raw("aimw").strip())   # v40 (DLL v80): 0 body heading / 1 gun yaw / 2 + gun pitch gate
except OSError: ctx.send("aimw")
ctx.on("aimw", lambda d: ctx.log(d.strip()))
T_START = time.time()   # v53t RUNSUM
DEADLINE = time.time() + float(sys.argv[1]) if len(sys.argv) > 1 and float(sys.argv[1]) > 0 else None   # v16: stop by itself so the cleanup below runs; v53m: 0 = no limit (auto-launch: until the game closes)
NOSTATE_S = 120.0   # [D] v59z26: no state packet at all this long after the main loop starts -> stop
GONE_S = 30.0   # v53m: no state packet for this long after the first one = game closed / match over (the bridge does not survive a reset, HANDOFF) -> stop
GONE_STEADY = _flag("gonesteady", True)   # s8t345: silence counted in the main loop's own steps (see the GAME GONE test in the loop)
GONE_STEP_MAX_S = 1.0   # [D] s8t345: one loop step counts at most this much silence (a normal step is <= PUMP_CAP_S + the tick, a SLOW loop 0.2-2 s)
_GONE = {"seq": None, "t": None, "q": 0.0}   # s8t345: last state packet number seen, last step time, silence so far (s)
print(f"brain v36: DLL built-in cover OFF, Python brain ON{' for %s s' % sys.argv[1] if DEADLINE else ''}. Reports go to bf42brain.log. Ctrl+C to stop.", flush=True)
ctx.log(f"brain v52b (DLL v102b, mine disarming): vehicles={VEH_ON} engineer={ENG_ON} medicseek={MEDSEEK_ON} grenades={GREN_ON} | vehicle data: {len(veh.data.get('vehicles', {}))} templates, map routes {len(veh.mapd.get('tank_routes', []))}")
ctx.log(f"SWITCHES {len(_sw.values())} from switches.txt" + (" (none: old single files / defaults)" if not _sw.values() else "") + f" | old single files still read for names not in it")   # v59z44
ctx.log(f"brain v36k nativethreat={'ON' if USE_NATIVE_THREAT else 'OFF'} | v37e switches grenades={GREN_ON} poseaim={POSE_ON} hug={_fmod.HUG_ON} crouchpeek={_fmod.CROUCH_PEEK}"); ctx.log(f"brain v28 start (PITCH_SIGN {__import__('brainlib.fight', fromlist=['x']).PITCH_SIGN:+.0f}) (cover blocker <= {__import__('brainlib.core', fromlist=['x']).COVER_NEAR_M} m, deadline {sys.argv[1] if DEADLINE else 'none'} s)")
last_print = 0.0; loop_max = 0.0
_slowst = None   # s8t498 SLOWSTACK (rules in slowstack.py)
try:
    from brainlib import slowstack as _slsm
    if _slsm.ON: _slowst = _slsm.Watch(ctx)
except Exception as e_: ctx.log(f"SLOWSTACK off {e_!r}")
PROF_EVERY = 4   # [D] v49j: sampled profile (1 loop in 4) so the run's timing stays close to normal
PROF = None   # v48s (step 3, USER 2026-10-30): CPU profile of the brain's own work (tick + audit, not the pump wait); switch profile.txt '1'
if _flag("sampleprof", False): from brainlib import sampleprof as _sp506; _sp506.start(os.path.join(HERE if "HERE" in globals() else os.path.dirname(os.path.abspath(__file__)), "bf42sample.txt")); ctx.log("SAMPLEPROF on -> bf42sample.txt")   # s8t506
if _flag("profile", False): import cProfile; PROF = cProfile.Profile(); ctx.log("PROFILE ON: tick + audit under cProfile (adds overhead; shares matter, not totals)")
GTEST_F = os.path.join(HERE, "grenadetest.txt")   # v36z11: one-shot grenade test instead of the brain loop
try:
    if os.path.exists(GTEST_F):
        os.remove(GTEST_F); from brainlib import gtest
        def _upkeep(now): items.refresh(now); items.flush(now); hits.tick(now); ab.tick(now); human.tick(now)
        if STARTWAIT is not None: STARTWAIT.done()   # s8t456
        gtest.run(ctx, items, human, ab, hits, _upkeep); DEADLINE = time.time()
    if LANES and NAV is not None and lanes_mod.WIDE:   # v49k: build the flank start fields of where the bots stand now (spawns, points) before driving them
        end_ = time.time() + 2.0
        while time.time() < end_ and not any(b_["kind"] == 2 for b_ in ctx.bots.values()): ctx.pump(time.time() + 0.05, stop_on_state=True)
        nb_, nw_, dt_ = lanes.prewarm([b_ for b_ in ctx.bots.values() if b_["kind"] == 2], PREWARM_S)
        ctx.log(f"PREWARM flank start fields: {nb_} built of {nw_} start cells in {dt_:.1f} s"); ctx.inc("prewarm_fields", nb_)
        ctx.log(f"COARSE {LEVEL}: {getattr(NAV, 'coarse_info', 'not built')}")   # v53j per-map block size
    if STARTWAIT is not None: STARTWAIT.done()   # s8t456: from here on the brain drives
    _status(f"controlling the bots on {LEVEL_INFO.get('key') or LEVEL} since {time.strftime('%H:%M:%S')} (start took {time.time() - _T_START:.0f} s)",
            chat=f"AI brain in control ({time.time() - _T_START:.0f} s start)")
    if _LVL39 and _flag("breaker", True):   # s8t339 (rules at brainlib/breaker.py): optional subsystems that throw every tick are switched off
        try:
            from brainlib.breaker import Breaker as _Brk39
            breaker39 = _Brk39(ctx, HERE, _LVL39, log=ctx.log)
            for c_, o_, a_, l_ in (("cmd_exc", commander, "tick", "commander (squads / tasks)"), ("score_exc", scorecard, "tick", "scorecard"), ("hr_exc", humanrec, "tick", "human recorder"),
                                   ("tk_exc", tickets, "tick", "live tickets"), ("seatswap_exc", getattr(crew.naval, "seatswap", None) if crew.naval is not None else None, "tick", "seat swap"),
                                   ("cmdlearn_exc", getattr(commander, "learn", None) if commander is not None else None, "tick", "commander learning"),
                                   ("spawnsel_exc", spawnsel, "tick", "spawn choice"), ("kitsel_exc", kitsel, "tick", "kit choice"), ("breach_exc", breach, "tick", "door breaching"),
                                   ("kz_exc", killz, "tick", "kill zones"), ("defc_exc", appr, "tick", "expected approaches"), ("survey_exc", survey, "tick", "strip survey"),
                                   ("kitgo_exc", kitpick, "want", "kit pick-up (new walks)"), ("gunuse_exc", gunuse, "tick", "gun use (new walks)"),
                                   ("vl_exc", vlearn, "tick", "vehicle learner"), ("vl_death_exc", vlearn, "death", "vehicle learner kill credits"),
                                   ("va_exc", vaudit, "tick", "vehicle use report (vehaudit)"),
                                   ("fa_exc", failaudit, "tick", "failure ledger (silent gunners)"),
                                   ("radio_exc", getattr(commander, "radio", None) if commander is not None else None, "tick", "commander radio"),
                                   ("vlrole_exc", vlearn, "role_fill", "vehicle roles from the data (vrolefill)")):
                breaker39.add(c_, o_, a_, l_)
            breaker39.add("tq_exc", crew.veh, "tq", "tiled vehicle list (back to the whole-map query)", off_value=None)
            if kitsel is not None: breaker39.add("kq_exc", kitsel, "gtq", "tiled ground-kit list (back to the whole-map query)", off_value=None)
            ctx.audit_sections.append(breaker39.report)
            if bundle39 is not None: bundle39.add("circuit breaker", breaker39.unresolved)
            ctx.log(f"BREAKER watching {len(breaker39.reg)} subsystems" + (f"; started OFF (tripped in earlier brains of this build): {sorted(breaker39.start_off)}" if breaker39.start_off else ""))
        except Exception as e_: breaker39 = None; ctx.log(f"BREAKER start failed {e_!r}")
    _T_LOOP0 = time.time()
    for q_ in _ra442:
        for l_ in q_: ctx.log(l_)
    try: ctx.log(f"STARTTIME {time.time() - _T_PROC442:.1f} s from the program's start to the first loop")
    except Exception: pass
    gcp_ = None   # s8t498 GCPAUSE (rules in brainlib/gcpause.py)
    try:
        from brainlib.gcpause import GcPause as _Gcp; gcp_ = _Gcp(ctx); gcp_.start()
    except Exception as e_: ctx.inc("gc_exc"); ctx.log(f"GCPAUSE start failed {e_!r}")
    ctx.log_buffered = True   # v59z179: tick() flushes the log once per loop (core.log / log_flush); off again after the loop
    while DEADLINE is None or time.time() < DEADLINE:
        t0 = time.time()
        try:
            ctx.ray_wait = 0.0; ctx.ray_batches = 0; ctx.ray_n = 0; ctx.gren_wait = 0.0   # v40l
            tp0 = time.time(); ctx.pump(tp0 + PUMP_CAP_S, stop_on_state=True); now = time.time(); ctx.inc("t_pump_ms", int(1000 * (now - tp0)))
            if gcp_ is not None: gcp_.tick()   # s8t498 GCPAUSE
            if freeze is not None:   # s8t338: before any planning - the stall detectors read ctx.frozen
                try: ctx.frozen = freeze.update(now, ctx.bots, getattr(ctx, "t_state", None), getattr(ctx, "human_pos", None), getattr(ctx, "human_fwd", None))
                except Exception: ctx.frozen = False; ctx.inc("freeze_exc")
            ctx.ray_flush(RAY_HALF)   # v59z100: the 2nd half of the tick's rays goes out one game frame later (see RAY_HALF)
            if ctx.__dict__.get("quit_req"):   # v59s: a new brain (new map / relaunch) took over
                ctx.log(f"BRAINQUIT: {ctx.quit_req} - stopping"); _autobrain_note(f"stopped for a new brain ({ctx.quit_req})"); _status("handed over to a new brain"); break
            if GONE_STEADY:
                # s8t345 (switch gonesteady; DISCUSS_WITH_BURD section 8: a test PC slept 32 min, two of three brains woke to a '1926 s' gap and stopped -
                # a hosting provider pausing / moving a virtual server does the same): the silence is counted in this loop's own steps, each at most
                # GONE_STEP_MAX_S, so time the brain itself was not running (system sleep, suspended process) or a clock change adds at most one step.
                # Reset by every new state packet (core s_seq). The limits (NOSTATE_S / GONE_S) are unchanged.
                sq_ = getattr(ctx, "s_seq", 0)
                if sq_ != _GONE["seq"]: _GONE["seq"] = sq_; _GONE["q"] = 0.0
                elif _GONE["t"] is not None: _GONE["q"] += min(max(0.0, now - _GONE["t"]), GONE_STEP_MAX_S)
                _GONE["t"] = now; quiet_ = _GONE["q"]
            else: quiet_ = (now - ctx.t_state) if getattr(ctx, "t_state", None) else (now - _T_LOOP0)
            if not getattr(ctx, "t_state", None) and quiet_ > NOSTATE_S:   # v59z26 (offline sim): no state packet ever arrived
                ctx.log(f"GAME GONE: no state packet in {quiet_:.0f} s since start - stopping"); _autobrain_note("no state packet ever - stopping"); _status("stopped - no game data"); break
            if getattr(ctx, "t_state", None) and quiet_ > GONE_S:
                ctx.log(f"GAME GONE: no state packet for {quiet_:.0f} s - stopping"); _autobrain_note("no state packets - game closed, stopping"); _status("stopped - the game closed"); break
            prof_on = PROF and ctx.stats.get("t_loops", 0) % PROF_EVERY == 0   # v49j: profile every PROF_EVERY-th loop (overhead on the rest = 0)
            if prof_on: PROF.enable()
            if _slowst is not None: _slowst.begin()   # s8t498 SLOWSTACK
            try: supply.track(); supply.measure(now); (ctx.hazards.tick(now) if getattr(ctx, "hazards", None) else None); bld_hotload(now); tick(now); audit.tick(time.time())   # v57: swimmers
            finally:
                if prof_on: PROF.disable()
            if ctx.__dict__.get("bomb_learner") is not None:   # s8t508 BOMBLEARN: a BOMBAUDIT line per bomb type every 5 min
                try: ctx.bomb_learner.audit(time.time())
                except Exception as e_: ctx.inc("bomblearn_exc"); (ctx.stats.get("bomblearn_exc", 0) <= 3) and ctx.log(f"BOMBAUDIT failed {e_!r}")
            if stuckaudit is not None:   # s8t337: the point-field rebuild after avoid changes
                try: stuckaudit.tick(now)
                except Exception as e_:
                    ctx.inc("selfaudit_exc")
                    if ctx.stats.get("selfaudit_exc", 0) <= 3: ctx.log(f"SELFAUDIT failed {e_!r}")
            for _wd79 in (watchdog, assume):   # s8t479: progress watchdog + assumption checks (each paces itself: 1 s / 2 s)
                if _wd79 is None: continue
                try: _wd79.tick(now)
                except Exception as e_:
                    ctx.inc("wdog_exc")
                    if ctx.stats.get("wdog_exc", 0) <= 3: ctx.log(f"WDOG/ASSUME tick failed {e_!r} " + traceback.format_exc().replace(chr(10), " | ")[-400:])
            if roundsum is not None and roundsum.n != _RC39["rn"]:   # s8t337 / s8t339: a new round closes the last one's ledgers (files + report + bundle)
                _rn39 = _RC39["rn"]; _RC39["rn"] = roundsum.n   # review s8t337: set first - a failing round end is not replayed every loop
                if _rn39 is not None and not _RC39.pop("hooked", False): _round_close39(now, "round")   # review s8t339: normally done in the tickets reset hook
            if (_MAP_SNAP is not None or (MOD_BUSY and SLOW_RELOAD)) and roundsum is not None and roundsum.n != _RLD["n"]:   # s8t336 (brainlib/reload.py): a new round - map data built since this brain loaded it?
                _RLD["n"] = roundsum.n; why_r = _rld.due(HERE, LEVEL_INFO, _MAP_SNAP, DEADLINE, _ma36.status, _ma36.running, auto=sys.argv[1:] == ["0"]) if _MAP_SNAP is not None else None   # review: DLL launches only (argv '0')
                if not why_r and MOD_BUSY and SLOW_RELOAD:   # s8t456 MODGENBG
                    from brainlib import reload as _rld; why_r = _rld.mod_due(HERE, MOD_BUSY[0], MOD_BUSY[1], DEADLINE, _lvmod.mod_lock, auto=sys.argv[1:] == ["0"])
                if why_r:
                    _RLD["why"] = why_r; ctx.inc("slow_reload"); ctx.log(f"RELOAD round {roundsum.n} start: {why_r} - this brain stops and starts a fresh one that loads it")
                    _autobrain_note(f"handing over to a fresh brain: {why_r}")
                    _status("new data finished - restarting the brain to load it (the game's own AI meanwhile, usually 15-30 s, up to ~2 min)", chat="AI brain: new data finished - restarting to load it (~30 s)"); break
            for i_p47, b_p47 in ctx.bots.items():   # s8t347 (DLL v105r personRows, switch humanrows): a human player's row - seen and fought like a soldier, never commanded
                if b_p47.get("person") and (i_p47, b_p47.get("pid")) not in _PERS47:
                    _PERS47.add((i_p47, b_p47.get("pid"))); ctx.inc("person_rows")
                    ctx.log(f"PERSON row {i_p47}: player id {b_p47.get('pid')} team {b_p47.get('team')} at ({b_p47['x']:.0f},{b_p47['z']:.0f}) - another human player; the bots see / hear / fight that player like any soldier, the brain never commands him ({len(_PERS47)} this session)")
            if modecheck47 is not None:   # s8t347: the vehicles showed another game mode than the one loaded -> a fresh brain loads that one (DLL launches only)
                try: mc_r = modecheck47.tick(now)
                except Exception as e_: mc_r = None; modecheck47 = None; ctx.log(f"MODECHECK failed {e_!r}")
                if modecheck47 is not None and not modecheck47.on: modecheck47 = None
                if mc_r == "restart":
                    if sys.argv[1:] == ["0"] and SLOW_RELOAD:
                        _RLD["why"] = f"game mode {LEVEL_INFO.get('mode')} loaded, the vehicles show another (Maps/{LEVEL_INFO.get('key')}/mode_seen.json)"; ctx.inc("mode_reload")
                        ctx.log(f"RELOAD {_RLD['why']} - this brain stops and starts a fresh one that loads it"); _autobrain_note(f"handing over to a fresh brain: {_RLD['why']}")
                        _status("the game mode differs from the one loaded - restarting the brain to load it (~30 s)", chat="AI brain: game mode differs - restarting to load it (~30 s)"); break
                    ctx.log("MODECHECK no restart (not a DLL launch or switch slowreload 0) - the next start loads the mode the vehicles showed")
            ctx.inc("t_loops")   # v36s; v38 audit
            if _slowst is not None: _slowst.end()   # s8t498 SLOWSTACK (rules in slowstack.py)
            loop_max = max(loop_max, time.time() - t0)
            if time.time() - t0 > 0.2 and ctx.rn("slowlog") < 30:   # v48z2: 0.4 -> 0.2 s (t96n loop max 277 ms, no SLOW line)   # v40i (audit a4: A6 = 20 loops > 0.4 s): where the time went
                ctx.inc("slowlog"); sg = getattr(ctx, "seg", (0, 0, 0, 0))
                ctx.log(f"SLOW loop {time.time() - t0:.2f} s: pump {now - tp0:.2f} pre {sg[0]:.2f} vision {sg[1]:.2f} plan {sg[2]:.2f} flush {sg[3]:.2f} | ray wait {ctx.ray_wait:.2f} s in {ctx.ray_batches} batches / {ctx.ray_n} rays, grenade hold {ctx.gren_wait:.2f} s | "
                        f"states {dict(__import__('collections').Counter(p.get('state') for p in ctx.plan.values()))}"
                        + " | top sections " + " ".join(f"{n_} {1000 * d_:.0f}" for d_, n_ in sorted(_TL, reverse=True)[:4])
                        + " | slow bots " + " ".join(f"bot{i_} {s_} {1000 * d_:.0f}" for d_, i_, s_ in sorted(_BT, key=lambda q_: q_[0], reverse=True)[:3]))   # v59z193 _TL / _BT (ms)
            if now - last_print > 2.0: last_print = now; ctx.send("planrep"); report(loop_max); loop_max = 0.0
        except Exception:
            ctx.log("EXCEPTION " + traceback.format_exc().replace("\n", " | ")); ctx.inc("exceptions")
            qb_ = getattr(ctx, "cur_bot", None)   # v49d (t96t2: one bot's KeyError froze all combat): quarantine that bot for QUAR_S, hand it to the native AI
            if qb_ is not None:
                ctx.__dict__.setdefault("quarantine", {})[qb_] = time.time() + QUAR_S; ctx.plan.pop(qb_, None); ctx.inc("quarantined")
                try: release(qb_)
                except Exception: pass
            ctx.cur_bot = None
finally:
    try: ctx.log_buffered = False; ctx.log_flush()   # v59z179: past the main loop every line is flushed again
    except Exception: pass
    def ab_line_():   # v53v: the last AB line's team hit / death figures (written every 2 s by ab.py)
        try: return ab.summary().split("|", 1)[1][:300]
        except Exception: return "-"
    try:   # v53t (USER 2026-11-01: answer many questions per run): one RUNSUM line with the counters each open question needs
        S_ = ctx.stats; g_ = lambda *ks: " ".join(f"{k}={S_.get(k, 0)}" for k in ks)
        lo_ = {w: round(sorted(a for a, _ in v)[len(v) // 2], 2) for w, v in (ctx.__dict__.get("launch_off") or {}).items() if v}
        ctx.log("RUNSUM loop " + f"{1000 * (time.time() - T_START) / max(1, S_.get('t_loops', 1)):.1f}ms " + g_("t_loops", "exceptions") + " | ADOPT/TEAM " + g_("team_from_row", "pid_from_row", "rocket_launch") +
                " | BOARD " + g_("board_start", "board_in", "boardseat_entered", "board_reply_noentry", "board_reply_err", "board_end_not") +
                " | TANKGUN " + g_("crew_main_shots", "crew_hit", "crew_miss", "crew_hit_gun", "crew_miss_gun", "crew_hit_gone", "crew_gate_fine", "crew_gate_fallback", "crew_fire_halt", "crew_tgt_keep", "crew_face_target", "crew_tgt_elev_skip", "crew_elev_move", "crew_elev_nomove", "crew_elev_drive", "crew_hull_traverse", "crew_arty_shots", "crew_arty_maskray", "crew_arty_masked", "crew_arty_short") + f" launch_off {lo_}" +
                " | MG " + g_("gun_mount", "gun_fire_ticks", "gun_hits", "gun_burst_pause") +
                " | SPREAD " + g_("crew_spread") + " | FLANK " + g_("crew_flank", "crew_flank_rej_deep", "crew_flank_rej_risk", "crew_flank_abort", "crew_flank_bound") +
                " | AT " + g_("vhunt_start", "vfight_start", "vfight_shots", "vfight_shot_confirmed_stand", "vfight_shot_confirmed_crouch") +
                " | ENG " + g_("repair_start", "vexp_start", "mines_laid", "mine_rej_base") + " | SUPPLY " + g_("ammo_rows_max", "supply_start_health", "supply_start_ammo", "supply_reached", "supply_end_ok", "supply_end_wait", "supply_end_time", "supply_end_nopath", "supply_abort_seen", "crew_repair_topup", "vmode_repair") + " | OPEN " + g_("open_move_obj", "open_move_cover", "open_move_side", "open_pause", "supp_bursts", "open_push", "open_tcover", "open_nocover", "open_cover_reached", "underfire_start", "underfire_engage", "underfire_cover", "underfire_nocover", "underfire_advance", "underfire_zigzag") + " | COVER " + g_("crew_cover_jobs", "crew_cover_move") +
                " | MOVE " + g_("crew_vavoid", "crew_vunjam", "board_end_full", "crew_path_skip_back", "crew_spread", "crew_stuck", "crew_unstick_fwd", "crew_unstick_rev", "obj_blocked", "seat_exit_hp", "board_end_time", "board_end_vehicle", "crew_rev_turn", "crew_rev_blocked", "crew_rev_short", "crew_corner_slow", "crew_stuck_held", "crew_cover_hold", "crew_bound_skip", "vlearn_prior", "vlearn_stuck", "vlearn_pass", "navlearn_start") +
                " | V58 " + g_("crew_face_retry", "crew_yield_req", "veh_yield", "veh_yield_side", "veh_yield_ahead", "veh_yield_far_side", "veh_yield_noroom", "veh_yield_arrived", "veh_yield_timeout",
                              "gflank_start", "gflank_behind", "gflank_full", "gflank_far", "gflank_paths", "gflank_end_behind", "gflank_end_rear", "gflank_end_no", "gflank_end_enemy", "gflank_end_time", "gflank_end_gun",
                              "obj_space_wait_start", "obj_space_wait", "space_samples", "fight_samples", "fight_close5", "fight_clump3", "crowded_rejected", "spot_tight_found", "spot_tight_none", "dodge_grenades", "dodge_start", "dodge_own_side", "dodge_enemy_side", "dodge_out", "dodge_inside", "dodge_missed", "dodge_arrived", "dodge_blocked", "dodge_no_clear_line", "dodge_short_run", "dodge_end", "dodge_pred_n", "dodge_pred_err_dm", "dodge_pred_err", "dodge_pred_far", "dodge_exc", "dodge_track_n", "dodge_track_rest", "dodge_track_moved", "dodge_end_moved", "gren_launch_blocked", "gren_spot_blocked", "learn_slope", "fm_gaveup_obj", "fm_rush", "fm_rush_end", "crew_arty_bat_kept", "hold_view_blind", "hold_view_some", "hold_view_good", "hold_sentry_up", "cmd_garrison_bound", "gunuse_expect_pick", "gunuse_unreach", "gunuse_3d", "gunuse_3d_done", "gunuse_3d_fail", "gun_watch_kept", "crew_arty_tgt_masked", "crew_arty_mask_stay", "crew_arty_shift_none", "crew_goal_held", "crew_goal_new", "crew_fire_wait_halt", "crew_fire_moving", "crew_arty_solo_has_gunner", "hold_gave_up", "space_close5", "space_close10", "obj_spread_full", "obj_spread_half", "obj_spread_full_mirror", "obj_spread_half_mirror", "obj_spread_none", "obj_spread_exc", "obj_spread_flip", "obj_spread_start", "obj_slot_change", "advance", "advance_skip_defend", "advance_from_fight", "cmove_fire", "cmove_burst_pause", "vexp_abort_danger", "atgun_task_skip_danger", "still_20s", "still_watchdog", "crew_water_stop", "crew_arty_solo_exit", "swim_ticks", "swim_obj", "swim_obj_stall", "swim_exit_plan", "swim_exit_stall", "swim_exit_noland", "swim_escape", "swim_exit_slow", "swim_ride_cp_noobj", "swim_ride_cp_exc", "swim_mem_drop", "swim_exit_real", "swim_exit_false", "swim_exit_unconfirmed", "swim_climb_aim", "swim_climb_via", "swim_climb_dry", "swim_climb_none", "swim_climb_found", "swim_climb_exc", "swim_climb_cap", "swim_team_note", "swim_team_used", "swim_team_clear", "swim_team_far", "blast_impacts", "blast_noted", "blast_obs_dmg", "blast_obs_none", "blast_obs_nohp", "blast_exc", "crew_blast_noradius", "crew_blast_rays", "crew_blast_ray_ok", "crew_blast_ray_far", "crew_blast_ticks", "crew_blast_shots", "crew_blast_friend", "crew_blast_exc", "f_close_watch", "f_close_watch_seen", "f_lost_close", "f_lost_far", "vis_close_rays", "underfire_close_stand", "hold_slot_calm", "hold_slot_contested", "hold_calm_window_in", "hold_calm_window_out", "hold_calm_in_cover", "hold_calm_out_cover", "hold_calm_out_open", "hold_capture_in", "hold_capture_out", "lane_cover_less", "lane_cover_same", "lane_cover_more", "learn_skip_vehicle", "swim_exit_ashore", "swim_exit_done", "swim_rim_deck", "underdeck_override", "underdeck_walk_ticks", "underdeck_walk_stall", "underdeck_exc", "swim_drop_none", "swim_drop_hold", "swim_drop_fight", "swim_drop_move", "swim_drop_nocover", "lane_main", "lane_left", "lane_right", "lane_field_pending", "climb_assigned", "climb_started", "climb_reached", "climb_stalled", "climb_timeout", "climb_walk", "climb_died", "climb_nopath", "v58_exc") +
                " | HAZ " + g_("haz_swim_exit", "haz_swim_max_s", "haz_wire_detour", "haz_wire_out", "haz_veh_detour", "haz_veh_inside", "haz_no_detour_vmoving", "haz_no_detour_veh", "haz_no_detour_wire") +   # v54 (USER: infantry avoid wire / vehicles)   # v53v: stuck vehicles / infantry, exits
                " | MAP " + g_("cp_changes", "obj_arrived") + " | AB " + ab_line_())   # v53v: flag changes; team hits / deaths (ab.py)
        ctx.log("RUNSUM2 V58R " + g_("crew_hit_gun", "crew_miss_gun", "obj_pick_none", "n3d_exit_open", "n3d_exit_open_drop", "n3d_exit_near_open", "slope_on", "slope_bots", "vhunt_skip_known", "crew_water_straight", "crew_water_stop") + " "
                + " ".join(f"{k}={v}" for k, v in sorted(S_.items()) if k.startswith(("crew_hit_gun_", "crew_miss_gun_", "deck_spawn_", "swim_board_", "swim_shore_board", "haz_swim_exit_boarding", "gun_ff_self_",
                                                                       "vfight_skip_empty", "vfight_end_empty", "vexp_skip_empty", "gun_at_skip_empty", "crew_tgt_skip_empty", "board_skip_burning",
                                                                       "deck_skip_shore", "deck_exit_underwater", "ferry_strand", "air_edge_", "gun_ff_hold", "air_avoid",
                                                                       "gun_nest_", "trans_gunner_", "crew_td_", "vfight_skip_mgnest", "human_seat",
                                                                       "alert_", "danger_matehit", "perc_matehit", "vfight_abort_inf", "wp_stop_aim", "air_trans_", "trans_pax_",
                                                                       "veh_vis_threat", "vehfire_", "gundir_", "danger_vehfire", "nest_", "pick_nest", "offmap_", "crew_yfix", "heli_liftsep", "fence_side", "fence_men", "fence_off", "fence_exc", "gunuse_stuck_walk", "gun_seat_cannon", "guntrap_caught", "guntrap_back", "guntrap_use", "guntrap_stay", "guntrap_exc", "heli_lzroad", "heli_pick_claimed", "crew_gunacc", "gun_acc_", "laneexit_", "vunder_", "atruck_", "tdrive_", "esc_leave", "vcover_", "crew_repair_hold_armour", "crew_repair_wait_armour", "gren_veh_", "spawnsel_land_wet", "spawnsel_trans_seat", "gunuse_ladder", "gunuse_raised", "lladder_"))))   # v59z167; v59z168 air_avoid; v59z170 nests / gunner jumps / TD / seated player; v59z171 alert / wild shots; v59z172 transport run-in / drops   # v58r: tank shots at AT guns per 50 m band, v58o-q counters; v59z166: deck spawns, swimmer boarding, v59z165 own-airframe frames
    except Exception as e_: ctx.log(f"RUNSUM failed {e_!r}")
    if PROF:   # v48s: top functions by own time and by cumulative time -> bf42profile.txt
        try:
            import pstats, io
            for key, fn in (("tottime", "w"), ("cumulative", "a")):
                buf = io.StringIO(); pstats.Stats(PROF, stream=buf).sort_stats(key).print_stats(45)
                open(os.path.join(HERE, "bf42profile.txt"), fn).write(f"==== sort {key} ====\n" + buf.getvalue())
            ctx.log("PROFILE written to bf42profile.txt")
        except Exception as e: ctx.log(f"PROFILE dump failed: {e}")
    report(loop_max); ctx.send("aimff"); ctx.send("aimw"); ctx.pump(time.time() + 0.2)
    if shipresv is not None:   # review s8t330: the pilots-only ship groups open again at once (the DLL keeps an entry 60 s)
        try: shipresv.close()
        except Exception: pass
    n_posed = len(ctx.posed); plans = list(ctx.plan); ctx.plan.clear()
    for i in plans: release(i)
    end = time.time() + STAND_UP_S + 0.1
    while time.time() < end: ctx.pump(time.time() + 0.05)
    for i in list(ctx.pending) + plans: ctx.send(f"ctl {i} 0 0 0")
    ctx.send("aimk")       # v30: DLL aim controller stats (frames computed, body read failures)
    ctx.send("wlock")      # v29d: log how many native item presses were blocked
    ctx.pump(time.time() + 0.3); ctx.send("wlock 0"); ctx.send("own 0"); ctx.send("adopt")   # v40v; v53n: log the adopted count (adopt stays as set until the next brain): native AI back when the brain stops
    ctx.send("nplan 0")   # v17: no 'auto 1' - built-in DLL cover AI retired (user 2026-10-26: it piled bots up); native AI resumes
    if _sw.flag("stepaside", True) and not _objmap(): ctx.send("native 1"); ctx.pump(time.time() + 0.2)   # s8t379 OBJNONATIVE: not on an objective map   # s8t370 review: v103x zeroed every AI row after a stop too (owned() never asked if a brain was alive) - 'native AI resumes' now holds; the next brain's first driving command takes them back
    ctx.log(f"stopped: released {len(plans)} bots ({n_posed} stood up first), nplan 0, DLL built-in cover stays OFF (native AI)")
    try:   # v48x: learned blocked cells of this run -> Maps\<Level>\learned_blocks.json (tools/navlearn.py bakes them into the routes)
        fp_ = NAV.save_learned() if NAV is not None else None
        ctx.log(f"NAVLEARN {len(NAV.learned) if NAV is not None else 0} cells this run" + (f" -> {fp_}" if fp_ else ""))
    except Exception as e: ctx.log(f"NAVLEARN save failed: {e}")
    try:   # v59z186: swim exits of this run -> Maps\<Level>\swim_exits.json (real exits / stalled exit targets)
        fs_ = NAV.save_swim_exits() if NAV is not None else None
        ctx.log(f"SWIMEXITS {ctx.stats.get('swim_exit_real', 0)} real exits, {ctx.stats.get('swim_exit_stall', 0)} stalls this run" + (f" -> {fs_}" if fs_ else ""))
    except Exception as e: ctx.log(f"SWIMEXITS save failed: {e}")
    try:   # v59z48: commander learning -> Maps\<Level>\cmdlearn.json (doctrine scores, attack points, defence / siege cells)
        if commander is not None and commander.learn is not None:
            fcl_ = commander.learn.save(time.time()); ctx.log(f"CMDLEARN saved -> {fcl_}")
    except Exception as e: ctx.log(f"CMDLEARN save failed: {e!r}")
    try:   # v54d: launch offsets + steer / turret calibration -> learned_calib.json (loaded at the next brain start)
        from brainlib import learnstore as _ls2; fl_ = _ls2.save(ctx, HERE); ctx.log(f"LEARNED saved: launch offsets {fl_[1]} weapons, {fl_[2]} calibrations -> {fl_[0]}")
    except Exception as e: ctx.log(f"LEARNED save failed: {e!r}")
    try:   # v54d: this round's blocked building / through-building links -> Maps\<Level>\bld_learned.json (applied from 2 rounds on)
        if NAV is not None and _flag("navlearn_auto", True):
            from brainlib.navauto import save_bld as _bld_save; fb_ = _bld_save(nav3d, NAV); ctx.log(f"NAVLEARN building links: {fb_[1]} new this round -> {fb_[0]}")
            oneway.save(NAV, ctx.log)   # s8t510
    except Exception as e: ctx.log(f"NAVLEARN building save failed: {e!r}")
    try:   # v54c (USER: vehicles learn and document routes like the infantry): stuck cells / drive-throughs -> Maps\<Level>\vnav_learned.json
        fv_ = crew.save_learned() if CREW_ON else None
        try: blast.save(ctx.log)   # v59z98
        except Exception as e_: ctx.log(f"BLASTLEARN save failed {e_!r}")
        ctx.log(f"VLEARN {len(crew.vn.ev) if crew.vn else 0} stuck cells, {len(crew.vn.passes) if crew.vn else 0} drive-through cells this round" + (f" -> {fv_}" if fv_ else ""))
    except Exception as e: ctx.log(f"VLEARN save failed: {e!r}")
    try:   # v59z69: strip survey results + this round's jump links (bots' stuck-jumps that got over, the local player's obstacle jumps)
        if survey is not None: survey.save()
        if NAV is not None:
            fj_ = mover.save_jumps(os.path.join(os.path.dirname(NAV.path), "human_jumps.json"), NAV)
            if fj_: ctx.log(f"JUMPNOTE {fj_[1]} jumps of this round saved -> human_jumps.json ({fj_[0]} links)")
            ff_ = mover.save_jump_failed(os.path.join(os.path.dirname(NAV.path), "jump_failed.json"))   # v59z100
            climbout.save(mover, NAV, ctx.log)   # s8t510
            if ff_ is not None: ctx.log(f"JUMPSPOT survey link results saved -> jump_failed.json ({ff_} links closed for good)")
    except Exception as e: ctx.log(f"SURVEY / JUMPNOTE save failed: {e!r}")
    try: nav3d.dump(os.path.join(HERE, "nav3d_dump.json"))   # v47e: the team graphs of this run
    except Exception as e: ctx.log(f"nav3d dump failed: {e}")
    print("brain stopped: released bots to the native AI (DLL built-in cover stays OFF)", flush=True)
    if roundsum is not None:
        try: roundsum.final(time.time())   # v59z53f
        except Exception as e_: ctx.log(f"ROUNDSUM final failed {e_!r}")
    try: _round_close39(time.time(), "stop")   # s8t337 / s8t339: the ledgers of the round cut by the stop
    except Exception as e_: ctx.log(f"SELFAUDIT final failed {e_!r}")
    if breaker39 is not None:   # s8t339: the breaker's record for the next start
        try: breaker39.stop()
        except Exception as e_: ctx.log(f"BREAKER stop failed {e_!r}")
    if scorecard is not None:
        try: scorecard.final(time.time())   # v59z47
        except Exception as e_: ctx.log(f"SCORECARD failed {e_!r}")
    try:   # v37d: bf42brain.log is rewritten by every run (r50 lost when r51 started at once) -> keep each run's summary in bf42runs.log
        logthread.sync(ctx.logf); lines = open(os.path.join(HERE, "bf42brain.log"), errors="replace").read().splitlines()
        keep = [l for l in lines if any(k in l for k in (" AB axis", " AB allies", "HITDIST", "SHOTDIST", "PEEKDBG", "TIMING", "EXCEPTION", "aimff ", "aimw ", "aimk tau", "wpk tau", "AUDIT ", "ROUND", "GUNYAW", "POSEDBG", "RNDX"))]
        last = {}
        for l in keep: last[l[9:] if l[9:].startswith(("AUDIT A", "AUDIT B", "ROUND bot")) and "=" not in l[9:20] else l[9:15]] = l   # v38b: audit details kept; v40d: every ROUND line
        with open(os.path.join(HERE, "bf42runs.log"), "a") as f:
            f.write(f"=== run end {time.strftime('%Y-%m-%d %H:%M:%S')} ({sys.argv[1] if len(sys.argv) > 1 else '-'} s)\n" + "\n".join(last.values()) + "\n")
    except Exception as e: print("bf42runs.log:", e)
    if _RLD.get("why"):   # s8t336 (brainlib/reload.py): the last step of a stop for fresh map data - the new brain binds the port once this process is gone (TAKEOVER_S)
        try:
            def _rld_log(m):
                _autobrain_note(m)
                try: ctx.log(m); logthread.sync(ctx.logf)
                except Exception: pass
            # review s8t336: a newer brain that asked this one to quit meanwhile (a game process restarted at the round change: the DLL launched its own)
            # loads the finished data itself - a respawn would fight it for the port and both could end
            try: ctx.pump(time.time() + 0.3)
            except Exception: pass
            if ctx.__dict__.get("quit_req"): _rld_log(f"RELOAD no respawn: a newer brain took over meanwhile ({ctx.quit_req})")
            else:
                # review s8t336: this stop's record (RUNSUM, the save lines, RELOAD) went into the log the round rotation had just opened - under the 200 KB a
                # new brain archives, so the fresh brain would overwrite it: archived here as logs/bf42brain_<time>_reload.log
                try:
                    logthread.sync(ctx.logf); ctx.logf.close(); os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
                    os.replace(os.path.join(HERE, "bf42brain.log"), os.path.join(HERE, "logs", time.strftime("bf42brain_%Y%m%d_%H%M%S") + "_reload.log"))
                    ctx.logf = logthread.open_log(os.path.join(HERE, "bf42brain.log"), "a")
                except Exception as e_: _autobrain_note(f"RELOAD log archive failed {e_!r}")
                try: ctx.tx_flush(); ctx.sock.close()   # the port is free at once for the fresh brain
                except Exception: pass
                if _rld.respawn(__file__, sys.argv[1:], HERE, log=_rld_log):
                    # review s8t336: the round rotation's report + gzip thread (roundsum._gzip, a daemon) still works on the round log just closed - an exit now
                    # would kill it (raw .log + a cut .gz); the fresh brain starts meanwhile, this process writes no log any more
                    try:
                        import threading as _th36; ctx.logf = open(os.devnull, "w")
                        for th_ in _th36.enumerate():
                            if "_gzip" in th_.name and th_.is_alive(): th_.join(timeout=120.0)
                    except Exception: pass
        except Exception as e_: _autobrain_note(f"RELOAD respawn failed {e_!r}")
