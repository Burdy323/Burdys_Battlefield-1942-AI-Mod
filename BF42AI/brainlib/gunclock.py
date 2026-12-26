"""s8t510 GUNCLOCK (switch gunclock): the watchdog's clocks do not count the time a man sat on a gun or held a place on purpose.
FACTS [V Broodseinde w560 - w566]: the clocks (bf42brain still_pos / pace_pos) belong to men on foot; a man on a gun is left out of the pass, but his record stayed. When he got up at the same place he had
'stood still' all that time: 'WATCHDOG bot2 still 166 s at (577.4,624.1) plan None' (he had fired the howitzer), bot29 595 s, five men off the machine gun at (663,776). And bot53 held Broodseinde 50 s at
(996.6,846.1) (OBJHOLD); the watchdog looked in the tick his plan had ended ('plan None'): 26 building links within 3 m were closed for the round. 23 of 63 alarms in five rounds were men with no plan.
THE SAME IN THE BUILDING MAP'S WALK (nav3d seg_t / stall): bot13 sat 91 s on the howitzer (578,624), bot46 stood at a window spot (924.5,980.5): 'N3FAIL segtimeout ... blocked 4 links' in the second they
moved on; falsefail.py, w560 - w566: 3 - 6 a round, 45 good links closed for the team, all at the guns' own exits (and since VEHBLD 553 more under the howitzer until it is asked again).
RULE [D]: a man who was away from the pass, or sat, starts with a new record; a man without a plan is stuck only after STILL_S without one (holds, fights, cover are plans)."""
from . import switches as _sw
ON = _sw.flag("gunclock", True)


busy = {}   # bot -> when he last had a plan that lets him stand


def note(plans, now):
    """called every pass before the watchdog"""
    for i, pl in plans.items():
        if pl and pl.get("state") not in (None, "OBJ"): busy[i] = now


def planless(i, now, s):
    """True = he has had no such plan for s seconds"""
    return not ON or now - busy.get(i, -1e9) >= s


GAP_S = 1.0   # [D] the walk is asked every 0.1 - 0.3 s


def paused(st, now):
    """nav3d's walk state st: its clocks stand still while nobody asks for the walk (a man on a gun, at a window, in a fight) -> seconds left out"""
    g = now - st.get("tick", now); st["tick"] = now
    if not ON or g <= GAP_S: return 0.0
    if st.get("seg_t") is not None: st["seg_t"] = min(now, st["seg_t"] + g)
    s = st.get("stall")
    if s: st["stall"] = (min(now, s[0] + g),) + tuple(s[1:])
    return g


def fresh(clocks, on, seated, sat):
    """clocks = (still_pos, pace_pos); on = [(i, b)] the men on foot of this pass; seated = ids known to sit; sat = the set of men who sat at the last pass -> number of records dropped"""
    if not ON: return 0
    here = {i: (i in seated or b.get("seated") == 1 or b.get("bseat") == 1) for i, b in on}; n = 0
    gone = {i for c in clocks for i in c if i not in here} | {i for i in sat if not here.get(i)}
    for i in gone: n += any([c.pop(i, None) is not None for c in clocks])
    sat.clear(); sat.update(i for i, s in here.items() if s); return n
