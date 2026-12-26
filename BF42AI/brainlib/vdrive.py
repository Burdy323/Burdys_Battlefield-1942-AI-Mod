"""v59z215 VEHICLE DRIVER (USER 2026-11-30 Anzio: 'The AI still seems to struggle with vehicles. I notice a lot of getting stuck behind objects/pulling
off roads to face random directions, the bots struggle to maintain there speed when turning and often have to come to a complete stop').
FACTS [V Anzio 12:46-12:57 log + replay + BF42AI.log DRVPROBE; session scratchpad stuck309.py / stuckturn309.py / fit309.py / rep_env309.py]:
 - 78 VSTUCK; in 48 of the 77 with a track the hull was TURNING ON THE SPOT as commanded (net 20-122 deg in the 3 s before), 44 of 78 on open map
   with no object within a hull length - the stuck rule (2.5 s of throttle, < 1 m moved) broke the turn off, backed up, re-planned and learned a wall.
 - wheeled vehicles still had the v53c turn speeds (2.5 m/s above 45 deg, 5 above 20): Willy / Kubelwagen spent 45 % of their driving on full lock at
   2.9-4.9 m/s (27 % of it coasting); the player's Willy took full lock at 15 m/s. Replay envelopes: smallest radius 4.6 m at 4-6 m/s, 7-9 m/s2 of
   side grip up to 20 m/s.
 - tracked / half-tracked hulls at full steer lose 1-3 m/s2 (M3Grant / M11-39: steer 0.15 turns 15-20 deg/s and still gains speed, 0.45 25-29 deg/s,
   1.0 20-43 deg/s and stops the vehicle; half-tracks 8 / 15 / 26 deg/s): the old law (full steer from 25 deg of error) spent 23-31 % of their driving
   on full lock at 1.0-2.6 m/s.
 - a route point counted as reached only within 2.5 m in a narrow stretch: the Willy of picture 1 circled (1240-1255,1272-1292) for 80 s because a car
   that cannot turn inside 5 m never hits a point beside it; the 'narrow' speed (3.5 m/s from 25 m before to the end) made the 56 m canal bridge,
   a 7 m lane, take 20 s.
HERE [D]: the route is a line the vehicle tracks (points are passed, not hit); ten times a second it picks one of a few arcs round the pure-pursuit arc -
the one that stays on open 1 m map, off other vehicles and off objects the feeler rays found, ends nearest the line and points along it; the steer gives that
arc's turn rate (fed back from the measured one), the speed is what the arc, the next corners, the free way ahead and the route's end allow (throttle,
coast or brake). Turns too tight to drive: a car swings round forward when the arc is free, else turns in three points; a tracked hull pivots, but
drives the turn as an arc while there is room. Two vehicles meeting in a lane each keep to their right. crew.follow() hands over to drive() (switch
vdrive); the stuck rule counts turning as moving (crew.stuck_check)."""
import heapq, json, math, os
from .core import occupied   # s8t347 (DLL v105s pcrew)
from .core import wrap
from . import slowmove as _slow500   # s8t500 SLOWMOVE
from . import switches as _sw506v

ON = True
# response per kind [V fit309 / env309]: yf = full-lock yaw rate deg/s at low speed, ex = its exponent in |steer|, grip m/s2 used for arcs, sus = turn
# rate (rad/s) a tracked hull holds without stopping, kmax = tightest arc driven forward (1/m)
KINDS = {"car": dict(grip=6.0, kmax=0.19, brake=4.0), "track": dict(yf=38.0, ex=0.55, sus=0.5, kmax=0.16, brake=3.0), "half": dict(yf=26.0, ex=0.8, sus=0.4, kmax=0.15, brake=3.0)}
MAN_K = {"car": 0.19, "half": 0.2}   # tightest circle of a manoeuvre (1/m): a half-track's full lock turns 26-35 deg/s at 1-3 m/s but only 3-11 from a standstill [V fit309] - it swings round moving
PULSE = {"track": (8.0, 2.0, 0.45, 2.5), "half": (8.0, 2.0, 0.95, 2.3)}   # s8t311: turn rate (deg/s) that starts / ends a pulse, steer at least, hull swing over the wanted rate that ends it
CAR_EX = 0.7                    # s8t311 (FACT [V DRVPROBE 21:44 round]: a car's turn is ~ steer^0.7 - at 0.2 steer 1.6-1.8 x what the linear law says; the Kubelwagen's learned gain sat at its cap)
PLAN_S = 0.1                     # an arc is chosen this often per vehicle
CORNER_W, CORNER_STEP = 8.0, 2.0
LA_T_TRK = 1.0
LA_MIN, LA_MAX, LA_T = 6.0, 24.0, 1.0   # look-ahead along the line: LA_MIN + LA_T x speed
ARC_STEP = 1.25                  # arc sample spacing (m)
DELTAS = (0.0, 0.02, -0.02, 0.045, -0.045, 0.08, -0.08, 0.13, -0.13)   # arcs tried: pursuit curvature + these (1/m)
W_KAP, W_HD, W_NOSE, W_SLOW = 3.0, 2.0, 1.5, 0.3
SIDE_M, SIDE_W = 2.0, 0.4        # soft cost of a blocked cell this far beside the hull's centre line
STOP_M = 1.3                     # it stops this far before the point where its centre's way is blocked
CAR_MAN_DEG, TRK_MAN_DEG, MAN_END_DEG = 75.0, 70.0, 35.0   # heading errors that start / end a manoeuvre
CAR_V_MAN, ARC_V_TRK, MAN_STILL_S = 5.0, 3.8, 1.2
OUT_M = 14.0                     # a hull with no room to turn looks this far straight ahead / behind for it
LANE_OK_M, LANE_V = 5.0, (5.0, 9.0)   # lane narrower than LANE_OK_M: first speed, narrower than 10 m: second
MEET_M, MEET_LAT_M, KEEP_R_M = 55.0, 3.5, 2.0   # an oncoming vehicle this near along the line (and this near to it) -> keep this far right
PASS_M, PASS_SHIFT_M = 30.0, 6.0   # a standing vehicle this near on the line is passed with at most this shift
# v59z216 GATES (USER 2026-11-30: 'Pile-ups still happen in the 4 m sandbag gap'. FACTS [V gaptraffic310.py, 3 vehicles each way through the Anzio gap, 16
# scenes]: 'keep right' alone left the hulls nose to nose in the lane - 211 jams, 4 of 96 never through; a lane is where a hull's MIDDLE may go, 1.5-3 m of real ground lie
# beyond it [V pass310.py / bridge310.py]): a stretch narrower than two half widths + GATE_PAIR_M (at most GATE_W) takes one direction at a time. Who came near
# first goes first; a vehicle follows one of its own direction that is in it while the other side has waited less than GATE_FAIR_S; waiting = GATE_STOP_M before it, GATE_SIDE_M to the right
GATE_W, GATE_LOOK_M, GATE_STOP_M, GATE_MAX_S, GATE_OFF_S = 8.5, 45.0, 13.0, 20.0, 12.0
GATE_PAIR_M, GATE_NEAR_M, GATE_FAIR_S, GATE_SIDE_M = 4.2, 34.0, 8.0, 4.0
BUMP_S = 15.0
OBJ_KEEP_S, OBJ_R = 6.0, 0.9     # an object a feeler ray hit is avoided this long
END_V = 1.5
WAIT_VEH_S, WAIT_QUEUE_S = 1.5, 10.0
SLOWLOOP_ON = _sw506v.flag("slowloop", True)   # s8t506: rule in loop
LOOP_M, LOOP_S = 12.0, 18.0      # a vehicle that drives but stays within this far for this long gains no way
G_LO, G_HI, G_MIN_N = 0.45, 1.6, 40   # turn gain per vehicle type: limits, ticks before it is used
REF_EVERY_S = 0.03
FREE_HW = 1.5
SKIP_M = 25.0                    # v59z216: a vehicle beside a later leg of its line (this far along it) has passed the points before it
REF_M, REF_WIN_M, REF_N, REF_CALLS = 45.0, 12.0, 1500, 40   # route legs this far ahead are checked on the 1 m map; search window round a bad leg / cells searched / legs refined per route at most
# s8t333 BRIDGE SQUEEZE (USER 2026-12-03 FH Foy: 'a Sherman could not get around a halftrack that was blocking the bridge despite there being enough room to
# squeeze by the sides. In cases like that as well, one bot should try and move the stuck vehicle out of the way'). FACTS [V bf42brain.log 03:21-03:26 +
# vnav.bin, scratchpad r333 gap.py]: bot47's M4A1Sherman stood at (1038,1031) behind the EMPTY M4A1 half-track (1044.3,1031.2) hd 80 that its crew had left
# (VABANDON 03:21:42 after 13 VJAMs behind an empty Opelblitz); the hull-centre band of the bridge is z 1028-1033.9; obstacles() grew the half-track to a
# symmetric box of half width 2.97 / half length 5.9 (max(front, rear) + our half width + 0.4 / 0.8) - no way left beside it (vdrive_pass_none +657), while
# its real hull (footprint -1.27..1.27, -2.77..3.8) leaves 2.8-3.0 m on the south side for a 2.6 m Sherman; nothing moved an empty friendly blocker (the
# player drove it off 03:26:08). NOW [D]: a standing vehicle with nobody in it counts with its real (asymmetric) footprint and pads of SQ_W_PAD / SQ_L_PAD
# (switch vsqueeze); a vehicle held RCLEAR_JAM_N times by one empty vehicle asks crew.rclear_ask for a man to drive it away (switch roadclear, crew.py);
# the third loop of an APC / jeep held by vehicles is no VABANDON (switch roadclear).
from . import switches as _sw
SQUEEZE_ON = _sw.flag("vsqueeze", True)
# s8t472 WRECKWALL (USER 2026-12-19 20:14 FH Alpenfestung pic 2: 'Can you make bots recognize vehicle wrecks and have them find a way around them or
# otherwise, wait until they respawn if no way around them is possible? ... they can't see them and drive straight into said wrecks'). FACTS [V replay
# 20261219-201410 + code]: an FH wreck stays a solid object 30 s (M4A1Sherman / Sherman105mm / M19), 35 s (M10), 20 s (GMC), 15 s (WillyMG) after its hp
# reached 0 and the DLL keeps listing it (VEHS '... hp 0.0/100.0'); obstacles() skipped every vehicle that is not alive, so the arcs and the jam rules
# never saw it. RULE [D]: a wreck is a standing empty hull (its real footprint, as SQUEEZE); held by the same wreck after one back-off / new route
# round it, the vehicle waits where it is until the wreck is gone. Switch wreckwall.
# s8t490 JAMTHERE (soak round 12-21 02:49 FH Goodwood [V]: supply truck bot42 backed off and drove up again 11 x in 70 s, 11 m from its goal, the flag Escoville: a Pak40 stands on it): held for the second time by
# something that stands, next to the end of its way = it is there; it stays, and the rule 'parked at our point' lets the driver out
JAMTHERE_ON = _sw.flag("jamthere", True); JAM_THERE_M = 14.0
WRECKWALL_ON = _sw.flag("wreckwall", True)
SQ_W_PAD, SQ_L_PAD = 0.15, 0.5
try: JAMMUTUAL_ON = _sw.flag("jammutual", True)   # s8t425 (rule in jam())
except Exception: JAMMUTUAL_ON = True
# s8t462 QUEUEAHEAD (USER 2026-12-18 'Fix the jam'. FACT [V sim s462 2, 13:58:17-14:00:50 to the sim's end]: Shermans bot3 (1331.7,903.3) hd 54 and bot53
# (1325,904) hd 90-100, 6.6 m apart at a beach edge (sea 0.17-0.41 m): bot3 stood 'vavoid' 2.5 min - the queue rule (vdrive_queue 16 -> 1354) took bot53 for the
# one in front of it because both faced east (heading dot 0.75 > 0.3) though bot53 stood BEHIND it (-5 m along bot3's hull); bot53, which had bot3 in front,
# waited WAIT_QUEUE_S, backed off and planned again into bot3 (VJAM x4)): the queue wait needs the other vehicle AHEAD along the way v drives (its centre in
# front of v's centre along the hull, astern when v reverses); one behind or beside is a jam as any other (the higher root waits 4-6 s, the other backs off
# and plans round it). 0 = as before
try: QUEUEAHEAD_ON = _sw.flag("queueahead", True)
except Exception: QUEUEAHEAD_ON = True
RCLEAR_HOOK = _sw.flag("roadclear", True)
RCLEAR_JAM_N = 2
# s8t427 SMOOTHDRIVE (USER 2026-12-11: 'driving awkwardly' + 'Let's do all of them'. FACTS [V replays 20261210/11 + 41 logs, scratchpad t427 lane.py, lanehum.py,
# brakeprobe.py, gear2-5.py]: the same car makes 3.6 hard slowings per km on the straight in the bots' hands, 1.1 in the player's; in a lane under 10 m the player
# drives a car at 16.4 m/s (median), an armoured vehicle at 15.9, the bots at 8.5 and 5.0 - LANE_V held everything at 9; an M125 held 8-10 m/s for 23 s on a dead
# straight road, 22 % of its samples coasting or braking; reverse throttle takes 4.4-7.6 m/s2 off, planned were 3-4; a T54 stands at a gear wall of 8.2 m/s and
# needs about 7 s without a steering tap or a throttle cut to pass it, each cut sends it back). NOW [D]: a lane's speed goes by how well the vehicle lies in it
# (heading error, distance off the line, bend ahead: all small -> LANE_VF, else LANE_V); the limit 4 m beside the line only where something is near; the target
# speed falls no faster than the vehicle can brake unless something is ahead; the throttle has a dead band (HOLD_BAND) instead of switching at one value; on open
# straights a tracked hull starts a turn later (PULSE_OPEN); arcs look further ahead at speed. Switch smoothdrive
SMOOTH_ON = _sw.flag("smoothdrive", True)
# s8t476 MANCIRCLE (USER 2026-12-19 21:56 FH Alpenfestung pic 1: a jeep 'took a really dumb route in multiple circles that accomplished nothing'). FACTS [V
# bf42brain.log 21:57:14-21:57:35, replay pid 208, vnav fine map (fm.py)]: bot19's WillyMG ran two full loops (heading -82 -> 178 -> 60 -> -62 -> 172 -> -129
# -> -21) round a fir tree at (1234-1238,408-414), 'why man F' / 'man R' for 20 s, while a truck cut in 7 m ahead; the look-ahead point on the bend round
# the tree falls back to 2-4 m ahead when the far ones are not clear (vdrive_noline 1984 this round), at a big angle that is INSIDE the jeep's full-lock
# circle (R = 1 / MAN_K = 5 m) - no forward turn ever reaches a point there: the hull orbits it. RULE: a target inside the full-lock circle on its side
# makes the turn a reverse one ('R', the nose swings toward it and the circle moves off it); a running forward turn switches the same way [D]
MANCIRCLE_ON = _sw.flag("mancircle", True)
MANCIRCLE_F = 0.9   # [D] inside = nearer the circle's centre than 0.9 x its radius
# s8t476 LANETURN (same round pics 3-4: a half-track 'stopped halfway across the bridge and blocked it'). FACTS [V log 22:00:34-22:01:28]: bot18's M3A1 on
# the first bridge (1190,445) hd 20 went 'support -> return' and turned on the 5 m deck ('man R'), stood crosswise (hd -51 .. -85) and the water rule held
# it 4 s at a time ('VWATERHOLD ... 9 cells ahead learned as blocked') until VLOOP #3 'the crew gets out'; a TRACKED hull with no room to turn already
# drove straight out first ('S'), wheels and half-tracks did not. RULE: every hull with no room to turn where it stands drives straight out first [D]
LANETURN_ON = _sw.flag("laneturn", True)
# s8t486 TRKWIDE. FACTS [V sim tank_mouth, same code]: the M4A1's half width went from 1.71 to its real 1.37 m (s8t487), under FREE_HW, so it drove on the map without the
# 1 m growth round objects: it cut the hairpin before the bridge (1187,432), its steer target jumped > 70 deg aside ('man P'), it hit the wall: 2 VSTUCK, 40-48 s;
# on the wide map 0 VSTUCK, 22 s. 26 FH types went under FREE_HW. RULE [D] (switch trkwide): a tracked hull up to FREE_HW keeps the wide map while its route is open there
# for TRKWIDE_M ahead; where it is not (a tight gap) it takes the tight one for TRKTIGHT_S. 0 = as before
# s8t486 23:28: OFF by default - mouth_rep (repeated goes with traffic): on 6 of 10 across, off 14 of 14; on a fresh, clear approach on 19-22 s, off 25-48 s
TRKWIDE_ON = _sw.flag("trkwide", False); TRKWIDE_M, TRKTIGHT_S = 9.0, 2.0
LANE_VF = {"car": (8.5, 16.0), "track": (7.0, 14.0), "half": (7.0, 12.0)}
LANE_E_DEG, LANE_OFF_M, LANE_K = 20.0, 3.0, 0.08
BRAKE_S = {"car": 2.8, "track": 2.5, "half": 2.5}     # m/s2 planned before bends and the end: mostly rolling out, as the player does (offline: 4.0 = 11 hard slowings / km, 2.5 - 3.0 = 0.5 - 1.0, the same mean speed)
BRAKE_H = {"car": 5.5, "track": 4.0, "half": 4.0}     # before an object or a vehicle ahead
HOLD_BAND = {"car": (0.4, 0.5), "track": (0.6, 1.0), "half": (0.6, 0.9)}   # m/s under the target the throttle comes back / over it it is cut
PULSE_OPEN = 11.0
BRAKE_FULL = 12.0   # m/s2 that full reverse throttle takes off while it is held (FACT [V replays, raw.py: 1.2 - 1.5 m/s per 0.1 s]); the brake is applied in pulses: the share of ticks it is held = wanted / BRAKE_FULL (whether the engine knows half a brake is not known)
BRAKE_OPEN = 0.35   # the most of it while nothing is ahead
ARC_FAR_V, ARC_FAR_M = 11.0, 26.0
# s8t427 TRAFFIC (USER 2026-12-11: 'colliding with objects'. FACTS [V replays 20261211-145649 / -155705 / -181305, scratchpad t427 vv.py]: of 110 crashes of a driven
# vehicle into another 73 were into one ahead that moved the same way (an M35 at 17.8 m/s into an M551 at 8.9, a Zil at 9.7 into a Type63 at 6.6), 24 into a standing
# one, 7 crossing, 6 oncoming): obstacles() moves the others on at their present speed, so one ahead never was in the way until it slowed. NOW [D]: a vehicle
# on our line that drives our way is followed FOLLOW_S behind + FOLLOW_M; on a road of any width an oncoming one makes us keep right. Switch traffic
TRAFFIC_ON = _sw.flag("traffic", True)
FOLLOW_M, FOLLOW_S, FOLLOW_K, FOLLOW_LOOK_M = 4.0, 0.9, 0.4, 50.0   # want = FOLLOW_M + FOLLOW_S x our speed; target = its speed + FOLLOW_K x (gap - want)
FOLLOW_WAIT_S = 5.0   # [D] a vehicle we followed stopped: this long we wait behind it before we pass
# s8t447 OVERTAKE (USER 2026-12-15: "I noticed the vehicles repeatedly stopping and going as they attempted to keep formation. Quicker vehicles should go
# around slower vehicles on the roads" + Dak Pek: "the traffic jams really bad on this map, despite quicker vehicles being able to drive past the traffic
# jam"). FACTS [V code]: lead() held every vehicle FOLLOW_S behind the one ahead that drove its way, at its speed, for good; passing() went round
# standing ones only (2 m/s or less); [V replay 20261215-032600, jam.py]: 190 stretches of 8 s+ with crewed vehicles stopped close together away
# from their spawns (3049 s), e.g. a PT76 108 s and a BMP-1 52 s at (825,495). RULE [D] (switch overtake): a vehicle we follow that drives
# OVT_DV slower than our own free speed (and under OVT_FRAC of it) on ground OVT_LW_M wide, with nobody coming toward us, is passed like a
# standing one (passing(): the side strip must be open), kept on our list while beside / behind us until we are clear ahead; lead() does not
# hold us behind it meanwhile (the obstacle brake still does)
OVERTAKE_ON = TRAFFIC_ON and _sw.flag("overtake", True)
OVT_DV, OVT_FRAC, OVT_LW_M, OVT_KEEP_S = 3.0, 0.8, 8.0, 0.6
KEEP_RW_M, MEET_LATW_M = 2.5, 4.5
if SMOOTH_ON:
    for k_ in KINDS: KINDS[k_]["brake"] = BRAKE_S[k_]
# s8t488 TURNPRIOR (USER 2026-12-21: data made right at a mod's first load, without Claude): a car type nobody has driven yet started from the same turn as every other (gain 1 = 0.2 1/m);
# the mod's data now holds each one's own circle from its wheels ('turn', tools/vehphys.py). FACT [V drive_learned.json, 23 car types with 300+ samples]: start gain
# 0.5 + 0.5 x k / 0.2 is off by 20 % on average, 1.0 by 27 % (worst 39 % against 60 %). The measured gain takes over after G_MIN_N samples as before. Switch turnprior
TURNPRIOR_ON = _sw.flag("turnprior", True)
TPR_K, TPR_LO, TPR_HI = 0.2, 0.6, 1.5
PLANE_VT = ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber")


class VDrive:
    def __init__(self, crew):
        self.c = crew; self._k = {}; self.hit = None; self.slip = self.mesh = None; self.fine_std = self.fine_wide = None; self.g = {}; self.path = None; self.dirty = False; self.fine = None; self.fkey = None; self.ref_t = -1e9   # g: vehicle name -> [turn gain, samples]
        from . import lanebook as _lb435; self.lb = _lb435.LaneBook(self) if _lb435.ON else None   # s8t435 LANEBOOK
    def load(self, path):
        """turn gains measured in earlier rounds (drive_learned.json)"""
        self.path = path
        try: d = json.load(open(path))
        except (OSError, ValueError): return 0
        if d.get("ver") != 2: return 0   # s8t311: gains of the linear steer law
        for k, q in (d.get("gain") or {}).items():
            if isinstance(q, list) and len(q) == 2: self.g[k] = [max(G_LO, min(G_HI, float(q[0]))), int(q[1])]
        return len(self.g)
    def save(self):
        if self.path and self.dirty:
            json.dump({"ver": 2, "note": "v59z215 brainlib/vdrive.py: measured turn (yaw rate per steer) over the fitted model, samples", "gain": {k: [round(q[0], 3), q[1]] for k, q in sorted(self.g.items())}}, open(self.path, "w"), indent=0)
    def gain(self, v):
        q = self.g.get((v.get("name") or "").lower()); return q[0] if q is not None and q[1] >= G_MIN_N else self.prior(v)
    def prior(self, v):
        """s8t488 TURNPRIOR: the turn gain a car type starts with, from its wheels"""
        d = (self.c.vdata.get((v.get("name") or "").lower()) or {}) if TURNPRIOR_ON else {}; k = (d.get("turn") or {}).get("k")
        return max(TPR_LO, min(TPR_HI, 0.5 + 0.5 * float(k) / TPR_K)) if k and (d.get("drive") or {}).get("type") == "c_ETCar" else 1.0
    def learn(self, v, d, kd, P, vs, yr, now):
        """the hull's answer to a steer held 0.5 s at speed, over what the model says -> the type's turn gain"""
        s, t0 = d.get("cs", 0.0), d.get("cs_t", now); a = abs(s)
        if a < 0.3 or now - t0 < 0.5 or vs < 2.5 or d.get("man_t") in ("P", "R", "B", "S"): return
        m = math.degrees(vs * a ** CAR_EX * 0.2 / (1.0 + (vs / 6.0) ** 2)) if kd == "car" else KINDS[kd]["yf"] * a ** P["ex"] * max(0.5, 1.0 - 0.06 * max(0.0, vs - 3.0))
        if m < 3.0: return
        r = max(0.2, min(2.5, yr * (1.0 if d.get("cs_h", 0.0) > 0 else -1.0) / m)); n = (v.get("name") or "").lower(); q = self.g.setdefault(n, [self.prior(v), 0])
        k = max(0.004, 1.0 / (q[1] + 20.0)); q[0] = max(G_LO, min(G_HI, q[0] + k * (r - q[0]))); q[1] += 1; self.dirty = True

    def kind(self, v):
        n = (v.get("name") or "").lower(); k = self._k.get(n)
        if k is None:
            d = (self.c.vdata.get(n) or {}); dr = d.get("drive") or {}
            kd = "car" if dr.get("type") == "c_ETCar" or (not dr.get("type") and v.get("vtype") == "VTScoutCar") else "half" if dr.get("steer_wheels") else "track"
            fp = d.get("footprint") or [-1.3, 1.3, -2.8, 2.9]
            k = self._k[n] = (kd, dict(KINDS[kd], g=1.0), max(abs(fp[0]), abs(fp[1])), max(0.5, fp[3]), max(0.5, -fp[2]), 1.0)
        g = self.gain(v)
        if abs(g - k[5]) > 0.05:   # the measured turn changes what this type can do
            P = dict(KINDS[k[0]]); P["kmax"] *= min(1.15, g)
            if k[0] != "car": P["yf"] *= g; P["sus"] *= min(1.2, g)
            P["g"] = g; k = self._k[n] = (k[0], P, k[2], k[3], k[4], g)
        return k

    # ---- the 1 m map (cells a player's vehicle drove through count as open, not over water: vnav 'opened') ----
    def map_(self, hw=1.2):
        """self.fine = the 1 m map for a hull of this half width (v59z216: the cells freed round objects are for hulls up to FREE_HW)"""
        vn = self.c.vn; n = (len(vn.opened), len(vn.fine), id(vn.free))
        if self.fkey != n:
            self.fkey = n; f = vn.fine; hard, slip = vn.hard, vn.slip1; self.slip = vn.slip; self.mesh = vn.mesh5
            if vn.free is not None:   # v59z216: cells blocked only by the map's growth round an object are open ground for a hull's middle (vclear.bin); the rim of a slope into water is not
                fi, sl = int.from_bytes(f, "little"), int.from_bytes(vn.slip1, "little"); fw_ = (fi | sl).to_bytes(len(f), "little"); f = ((fi & ~int.from_bytes(vn.free, "little")) | sl).to_bytes(len(f), "little")
            else: fw_ = f
            if vn.opened:
                f = bytearray(f); fw_ = bytearray(fw_); m = 0
                for k in vn.opened:
                    cx, cz = (k % vn.w) * vn.c, (k // vn.w) * vn.c
                    for a in range(int(vn.c)):
                        for b in range(int(vn.c)):
                            fx, fz = int(cx + a), int(cz + b)
                            if 0 <= fx < vn.fw and 0 <= fz < vn.fh and not (vn.wetf is not None and vn.wetf(vn.x0 + fx + 0.5, vn.z0 + fz + 0.5)):
                                q = fz * vn.fw + fx
                                if hard is not None and ((hard[q >> 3] | slip[q >> 3]) >> (q & 7)) & 1: continue   # v59z216: the whole 4 m cell is not open - an object's metal, a slope into water
                                f[q >> 3] &= ~(1 << (q & 7)) & 255; fw_[q >> 3] &= ~(1 << (q & 7)) & 255; m += 1
                self.c.ctx.stats["vdrive_opened_m2"] = m
            # v59z219: mesh_open levels (FH Omaha): the metal is only tested by the arcs (below), not grown into the map - the planner's routes run through it: 24 routes 17 done at 2.8 m/s grown, 24 at 7.6 m/s not (8.8 ignoring it; the metal solid: 11 / 9 / 5 done)
            self.fine_std, self.fine_wide = f, fw_
        self.fine = self.fine_wide if hw > FREE_HW else self.fine_std
        return self.fine
    def fo(self, x, z):
        vn = self.c.vn; fx, fz = int(x - vn.x0), int(z - vn.z0)
        if not (0 <= fx < vn.fw and 0 <= fz < vn.fh): return False
        q = fz * vn.fw + fx; return not ((self.fine[q >> 3] >> (q & 7)) & 1)
    def clear_hw(self, d, pth, kd, hw, x, z, now):
        """s8t486 TRKWIDE: the half width whose map this hull drives on now"""
        if not TRKWIDE_ON or kd != "track" or hw > FREE_HW or not pth or now < d.get("tight_t", 0.0): return hw
        self.map_(9.0); a, left = None, TRKWIDE_M; px, pz = x, z
        for p in pth[:6]:
            L = math.hypot(p[0] - px, p[1] - pz); f = min(1.0, left / L) if L > 1e-6 else 1.0; q = (px + (p[0] - px) * f, pz + (p[1] - pz) * f)
            if a is None: a = (x + (q[0] - x) * 0.5, z + (q[1] - z) * 0.5)   # not the hull's own cells: beside a wall they read closed
            if not self.line_fine(a, q): d["tight_t"] = now + TRKTIGHT_S; self.c.ctx.inc("vdrive_trk_tight"); return hw
            a = q; px, pz = p[0], p[1]; left -= L
            if left <= 0.0: break
        self.c.ctx.inc("vdrive_trk_wide"); return 9.0
    def line_fine(self, a, b):
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]))); vn = self.c.vn; fine, fw, fh = self.fine, vn.fw, vn.fh
        x, z = a[0] - vn.x0, a[1] - vn.z0; sx, sz = (b[0] - a[0]) / n, (b[1] - a[1]) / n
        for _ in range(n + 1):
            fx, fz = int(x), int(z)
            if not (0 <= fx < fw and 0 <= fz < fh): return False
            q = fz * fw + fx
            if (fine[q >> 3] >> (q & 7)) & 1: return False
            x += sx; z += sz
        return True
    def line_hard(self, a, b):
        """s8t462 SHOREFIRST (4): no object's metal (vnav.hard, the 1 m layer) on the line a-b - for a hull wading in the sea, where the 1 m map marks every
        water cell; True when the map has no such layer"""
        vn = self.c.vn; hard = getattr(vn, "hard", None)
        if hard is None: return True
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]))); fw, fh = vn.fw, vn.fh
        x, z = a[0] - vn.x0, a[1] - vn.z0; sx, sz = (b[0] - a[0]) / n, (b[1] - a[1]) / n
        for _ in range(n + 1):
            fx, fz = int(x), int(z)
            if not (0 <= fx < fw and 0 <= fz < fh): return False
            q = fz * fw + fx
            if (hard[q >> 3] >> (q & 7)) & 1: return False
            x += sx; z += sz
        return True
    def line_wide(self, a, b, half):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if d < 1e-6: return self.fo(*a)
        px, pz = -(b[1] - a[1]) / d * half, (b[0] - a[0]) / d * half
        return self.line_fine(a, b) and self.line_fine((a[0] + px, a[1] + pz), (b[0] + px, b[1] + pz)) and self.line_fine((a[0] - px, a[1] - pz), (b[0] - px, b[1] - pz))
    def span(self, x, z, nx, nz, lim):
        if not self.fo(x, z): return 0.0, 0.0
        vn = self.c.vn; fine, fw, fh = self.fine, vn.fw, vn.fh; out = []; x -= vn.x0; z -= vn.z0
        for sx, sz in ((nx * 0.5, nz * 0.5), (-nx * 0.5, -nz * 0.5)):
            d = 0.0; px, pz = x + sx, z + sz
            while d < lim:
                fx, fz = int(px), int(pz)
                if not (0 <= fx < fw and 0 <= fz < fh): break
                q = fz * fw + fx
                if (fine[q >> 3] >> (q & 7)) & 1: break
                d += 0.5; px += sx; pz += sz
            out.append(d)
        return out[0], out[1]

    # ---- geometry ----
    def arc(self, x, z, h, kap, S, sg, obs, spd, front, hw=1.2):
        """(free m, end x, z, heading, what stopped it, nose hits): the hull centre's way along an arc (kap = heading change per m travelled, sg -1 =
        backwards) on the 1 m map and among obs; a start inside blocked cells is free until the first open one"""
        vn = self.c.vn; fine, fw, fh, x0, z0 = self.fine, vn.fw, vn.fh, vn.x0, vn.z0; slip = self.slip; mesh = self.mesh; raw = vn.fine; mop = vn.mesh_open; hard = vn.hard; ins_s = ins_m = True   # v59z216: mesh = where an object's metal really is
        n = max(1, int(S / ARC_STEP)); st = S / n; inside = True; nose = 0; free = 0.0; what = None; ch = h; ins = {}
        for (ox, oz, ohs, ohc, ow, ol, ovx, ovz, _r) in obs:
            dx, dz = x - ox, z - oz; pa, pl = ol - abs(dx * ohs + dz * ohc), ow - abs(dx * ohc - dz * ohs)
            if pa > 0.0 and pl > 0.0: ins[(ox, oz)] = min(pa, pl)
        for q in range(1, n + 1):
            m = ch + kap * st * 0.5; x += math.sin(m) * st * sg; z += math.cos(m) * st * sg; ch += kap * st
            fx, fz = int(x - x0), int(z - z0)
            if 0 <= fx < fw and 0 <= fz < fh: bi = fz * fw + fx; bl = (fine[bi >> 3] >> (bi & 7)) & 1
            else: bl = 2
            if bl:
                if not inside: what = "map"; break
                if hard is not None and bl != 2 and (hard[bi >> 3] >> (bi & 7)) & 1:
                    if q > 2: what = "map"; break
            else: inside = False
            # the hull's front: the map is grown by the half width, so metal meets metal where a blocked cell's neighbours are blocked too (deep); its two corners every other step
            sn, cs = math.sin(ch) * sg, math.cos(ch) * sg; slp = msh = False
            if mesh is not None:   # v59z216: metal, whatever blocked ground the hull stands on (a start against it is free for its first steps)
                for la in (0.0, hw, -hw):
                    fx, fz = int((x + sn * front + cs * la - x0) * 2.0), int((z + cs * front - sn * la - z0) * 2.0)
                    if 0 <= fx < fw * 2 and 0 <= fz < fh * 2:
                        bi = fz * fw * 2 + fx
                        if (mesh[bi >> 3] >> (bi & 7)) & 1:
                            bi = (fz >> 1) * fw + (fx >> 1)
                            if not mop and not (raw[bi >> 3] >> (bi & 7)) & 1: continue   # s8t311 (FACT [V round 21:46:10-21:46:38 + meshopen311.py]: the canal bridge's cross beams (x 1177.5, 1205.5-1207.5) lie across its open lane - a Grant backed off there twice): what the game's map calls open is driven over
                            if not ins_m or q > 2: what = "map"; break
                            msh = True
                if what: break
                if not msh: ins_m = False
            for la in ((0.0,) if q & 1 else (0.0, hw, -hw)):
                fx, fz = int(x + sn * front + cs * la - x0), int(z + cs * front - sn * la - z0)
                if not (0 < fx < fw - 1 and 0 < fz < fh - 1): nose += 1; continue
                bi = fz * fw + fx
                if not (fine[bi >> 3] >> (bi & 7)) & 1: continue
                if slip is not None and (slip[bi >> 3] >> (bi & 7)) & 1:   # v59z216: a slope into water under its front (a start there is free until it is off it)
                    if not ins_s or q > 4: what = "map"; break
                    slp = True
                if la == 0.0: nose += 1
                bi -= 1
                if not (fine[bi >> 3] >> (bi & 7)) & 1: continue
                bi += 2
                if not (fine[bi >> 3] >> (bi & 7)) & 1: continue
                bi -= 1 + fw
                if not (fine[bi >> 3] >> (bi & 7)) & 1: continue
                bi += 2 * fw
                if (fine[bi >> 3] >> (bi & 7)) & 1:
                    if not inside: what = "map"; break
            if what: break
            if not q & 1 and not slp: ins_s = False
            if not q & 1:   # room beside the hull: a soft cost (keeps off walls and corners where there is room)
                for la in (SIDE_M, -SIDE_M):
                    fx, fz = int(x + cs * la - x0), int(z - sn * la - z0)
                    if 0 <= fx < fw and 0 <= fz < fh:
                        bi = fz * fw + fx
                        if (fine[bi >> 3] >> (bi & 7)) & 1: nose += SIDE_W
            if obs:
                t = (free + st) / max(spd, 2.5)
                for (ox, oz, ohs, ohc, ow, ol, ovx, ovz, _r) in obs:
                    dx, dz = x - ox - ovx * t, z - oz - ovz * t; pa, pl = ol - abs(dx * ohs + dz * ohc), ow - abs(dx * ohc - dz * ohs)
                    if pa > 0.0 and pl > 0.0:
                        dp = min(pa, pl); d0 = ins.get((ox, oz))
                        if d0 is not None and dp <= d0 + 0.03: ins[(ox, oz)] = dp; continue   # it stood inside that box (side by side, bumper to bumper) and this way leads out of it
                        what = "veh" if _r is not None else "obj"; self.hit = _r; break
                if what: break
            free += st
        return free, x, z, ch, what, nose

    def pos(self, ov):
        """x, z, heading unit vector of a vehicle: its brain driver's row (every tick) before the vehicle row (every 0.5 s)"""
        dr = self.c.driver_of(ov); b = self.c.ctx.bots.get(dr) if dr is not None else None
        if b is not None and b.get("ox") is not None and b.get("hd") is not None and math.hypot(b["ox"] - ov["x"], b["oz"] - ov["z"]) < 12.0:
            from . import vehicles as _vh477; import time as _t477
            h = math.radians(_vh477.hull_hd(b, ov, _t477.time())); return b["ox"], b["oz"], math.sin(h), math.cos(h)   # s8t477 HULLHD
        fx, fz = ov.get("fx") or 0.0, ov.get("fz"); fz = 1.0 if fz is None or (fz == 0.0 and fx == 0.0) else fz; n_ = math.hypot(fx, fz) or 1.0   # s8t333: a heading of exactly +-90 (fz 0.0) was read as 45
        return ov["x"], ov["z"], fx / n_, fz / n_
    def off_level(self, ov, x, z, y, lim=4.0):
        """not on our level (over / under a bridge, in the air). s8t427 TRAFFIC (FACT [V replays, vv2.py]: more than 4 m of height apart counted as another level - 1 of 73 crashes into a
        vehicle ahead and 3 of 6 head-on ones had that on a hill 1-3 s before): on a slope both stand on their own ground"""
        dy = abs((ov.get("y") or 0.0) - y)
        if dy <= lim: return False
        if not TRAFFIC_ON or dy > 0.6 * math.hypot(ov["x"] - x, ov["z"] - z): return True
        vn = self.c.vn; a, b = vn.height(ov["x"], ov["z"]), vn.height(x, z)
        return a is None or b is None or abs(((ov.get("y") or 0.0) - a) - (y - b)) > 3.0
    def obstacles(self, v, d, x, z, y, hw, now):
        """other vehicles (grown by half our width) and objects the feeler found, within 35 m: (x, z, sin hd, cos hd, half width, half length, vx, vz, root)"""
        out = []; c = self.c
        for r_, ov in c.veh.v.items():
            wk_ = not c.veh.alive(ov)   # s8t472 WRECKWALL: a wreck stays solid while it is listed
            if abs(ov["x"] - x) > 45.0 or abs(ov["z"] - z) > 45.0 or r_ == v["root"] or (wk_ and not WRECKWALL_ON) or self.off_level(ov, x, z, y): continue
            if hasattr(c, "other_level") and c.other_level(v, ov): continue   # s8t424 DECKLEVEL: the M113 under the deck was 4-5 m below, 6 m aside
            ox, oz, fx, fz = self.pos(ov); dx, dz = ox - x, oz - z
            if (abs(dx) > 35.0 or abs(dz) > 35.0) and ov.get("vtype") not in PLANE_VT: continue
            hb = c.plane_hull(ov) if hasattr(c, "plane_hull") else None
            if hb:   # s8t425 PLANEHULL (rule at crew.PLANEHULL_ON): a plane / helicopter = its real outline
                sp = ov.get("speed") or 0.0; vx, vz = (ov.get("vx") or 0.0, ov.get("vz") or 0.0) if sp > 1.0 else (0.0, 0.0)
                for (x0_, x1_, z0_, z1_) in hb:
                    cl, cw = (z0_ + z1_) * 0.5, (x0_ + x1_) * 0.5
                    out.append((ox + fx * cl + fz * cw, oz + fz * cl - fx * cw, fx, fz, (x1_ - x0_) * 0.5 + hw + 0.4, (z1_ - z0_) * 0.5 + hw + 0.4, vx, vz, r_))
                continue
            fp = (c.vdata.get((ov.get("name") or "").lower()) or {}).get("footprint")
            if ov.get("vtype") in ("VTFighter", "VTDiveBomber", "VTBomber", "VTLevelBomber", "VTTorpedoBomber"): ow = ol = c.veh_size(ov) if hasattr(c, "veh_size") else 6.0
            elif fp: ow, ol = max(abs(fp[0]), abs(fp[1])), max(abs(fp[2]), abs(fp[3]))
            else: ow, ol = 1.5, 3.2
            sp = ov.get("speed") or 0.0; vx, vz = (ov.get("vx") or 0.0, ov.get("vz") or 0.0) if sp > 1.0 else (0.0, 0.0)
            if fp and ov.get("vtype") not in PLANE_VT and ((SQUEEZE_ON and sp < 0.5 and not occupied(ov)) or wk_):   # s8t333: an empty standing vehicle = its real hull; s8t472: a wreck too
                cl, cw = (fp[3] + fp[2]) * 0.5, (fp[1] + fp[0]) * 0.5
                out.append((ox + fx * cl + fz * cw, oz + fz * cl - fx * cw, fx, fz, (fp[1] - fp[0]) * 0.5 + hw + SQ_W_PAD, (fp[3] - fp[2]) * 0.5 + hw + SQ_L_PAD, 0.0, 0.0, r_)); continue
            out.append((ox, oz, fx, fz, ow + hw + 0.4, ol + hw + 0.8, vx, vz, r_))
        dm = getattr(c, "dmem", None)
        if dm is not None:   # s8t427 CRASHMEM: places many vehicles crashed into, from this and earlier rounds
            for q in dm.objects(x, z): out.append((q[0], q[1], 0.0, 1.0, OBJ_R + hw, OBJ_R + hw, 0.0, 0.0, None))
        ob = d.get("objs")
        if ob:
            ob[:] = [q for q in ob if now < q[2]]
            for w in ob: out.append((w[0], w[1], 0.0, 1.0, OBJ_R + hw, OBJ_R + hw, 0.0, 0.0, None))
        return out

    # ---- the route as a line ----
    def advance(self, st, d, pth, x, z, hull, spd, now):
        """drops passed route points; False when the route's end is reached (st['path'] None)"""
        vn = self.c.vn; key = (id(pth), pth[-1])
        if d.get("key") != key:
            d["key"] = key; d["p0"] = (x, z); d.pop("man", None); d["tp"] = -1e9; d["ref"] = set(); d["ref_n"] = 0; d["ref_try"] = 0
            while len(pth) > 1 and math.hypot(pth[0][0] - x, pth[0][1] - z) < 12.0 and abs(wrap(math.degrees(math.atan2(pth[0][0] - x, pth[0][1] - z)) - hull)) > 100.0 \
                    and abs(wrap(math.degrees(math.atan2(pth[1][0] - x, pth[1][1] - z)) - hull)) < abs(wrap(math.degrees(math.atan2(pth[0][0] - x, pth[0][1] - z)) - hull)):
                d["p0"] = pth.pop(0)
        ra = min(6.0, 2.5 + 0.3 * spd); wade_ = bool(st.get("wade"))   # s8t462 SHOREFIRST (4): crew sets st['wade'] for a land vehicle wading in the sea
        for _ in range(8):
            if len(pth) < 2: break
            q, n = pth[0], pth[1]; ux, uz = n[0] - q[0], n[1] - q[1]; L = math.hypot(ux, uz)
            if L < 1e-3: d["p0"] = pth.pop(0); continue
            ux /= L; uz /= L; dx, dz = x - q[0], z - q[1]; t = dx * ux + dz * uz; lat = abs(dx * uz - dz * ux)
            tf = min(L, max(0.0, t) + 4.0)
            if math.hypot(dx, dz) < ra or (t > 0.0 and lat < 7.0 and (self.line_fine((x, z), (q[0] + ux * tf, q[1] + uz * tf)) or (wade_ and self.line_hard((x, z), (q[0] + ux * tf, q[1] + uz * tf))))): d["p0"] = pth.pop(0)
            else: break
        # v59z216 (FACT [V drive310.py #38, the Anzio gap]: the 1 m search left a 1 m sideways step (1158,1302) -> (1159,1302) in the line; a car that drove by 4 m
        # beside it was never 'past' that step - it turned round inside the gap to reach it): also on a later leg within SKIP_M along the line -> there
        if len(pth) > 2 and now - d.get("skip_t", 0.0) > 0.2:
            d["skip_t"] = now; acc = 0.0; hit = None; h = math.radians(hull); fx, fz = math.sin(h), math.cos(h)
            for j in range(1, min(len(pth), 8)):
                a, b = pth[j - 1], pth[j]; ux, uz = b[0] - a[0], b[1] - a[1]; L = math.hypot(ux, uz)
                if L < 1e-3: continue
                ux /= L; uz /= L; t = (x - a[0]) * ux + (z - a[1]) * uz; lat = abs((x - a[0]) * uz - (z - a[1]) * ux)
                if t > 0.0 and t < L + 2.0 and lat < 5.0 and fx * ux + fz * uz > 0.3:
                    tf = min(L, t + 4.0)
                    if self.line_fine((x, z), (a[0] + ux * tf, a[1] + uz * tf)) or (st.get("wade") and self.line_hard((x, z), (a[0] + ux * tf, a[1] + uz * tf))): hit = j
                acc += L
                if acc > SKIP_M: break
            if hit is not None and hit > 0:
                d["p0"] = pth[hit - 1]; del pth[:hit]; self.c.ctx.inc("vdrive_skip")
        q = pth[0]
        if len(pth) == 1:
            p0 = d["p0"]; ux, uz = q[0] - p0[0], q[1] - p0[1]; L = math.hypot(ux, uz) or 1.0
            past = ((x - q[0]) * ux + (z - q[1]) * uz) / L
            if math.hypot(q[0] - x, q[1] - z) < 4.2 or (past > 0.0 and math.hypot(q[0] - x, q[1] - z) < 9.0): st["path"] = None; st["path_done"] = now; return False
        return True

    def refine(self, d, pth, x, z, now):
        """legs of the coarse route (4 m cells, half of their 1 m cells may be blocked) that cross blocked 1 m cells within REF_M ahead are replaced by a
        search on the 1 m map with a clearance cost; each leg is looked at once"""
        vn = self.c.vn; ok = d.setdefault("ref", set()); a = d["p0"] if math.hypot(d["p0"][0] - x, d["p0"][1] - z) < 6.0 else (x, z); acc = 0.0; k = 0
        while k < len(pth) and acc < REF_M:
            b = pth[k]; lk = (round(a[0], 1), round(a[1], 1), round(b[0], 1), round(b[1], 1)) if k else (round(a[0] / 6.0), round(a[1] / 6.0), round(b[0], 1), round(b[1], 1)); acc += math.hypot(b[0] - a[0], b[1] - a[1])
            if lk not in ok:
                if not self.line_wide(a, b, 0.6) and d.get("ref_n", 0) < REF_CALLS:
                    if now - self.ref_t < REF_EVERY_S: return   # one search per loop for all vehicles (a search is 2-12 ms); this leg next time
                    self.ref_t = now; kb = min(len(pth) - 1, k + d.get("ref_try", 0)); d["ref_n"] = d.get("ref_n", 0) + 1
                    pts = self.fine_path(a, pth[kb]); self.c.ctx.inc("vdrive_refine" if pts else "vdrive_refine_none")
                    if not pts and kb < len(pth) - 1 and d.get("ref_try", 0) < 2: d["ref_try"] = d.get("ref_try", 0) + 1; return   # to the point after it next time
                    d["ref_try"] = 0; ok.add(lk)
                    if pts:
                        new = pts[1:] or pts   # (a one-point way: the route ends at the open cell it stands in - an empty one left the route without a point)
                        while len(new) > 1 and math.hypot(new[0][0] - a[0], new[0][1] - a[1]) < 2.5 and self.line_fine(a, new[1]): new.pop(0)   # v59z216: no 1 m steps in the line
                        pth[k:kb + 1] = new; p_ = a
                        for q in new: ok.add((round(p_[0], 1), round(p_[1], 1), round(q[0], 1), round(q[1], 1))); p_ = q
                        return
                ok.add(lk)
            a = b; k += 1

    def fine_path(self, a, b):
        """A* on the 1 m map from a to b inside their box + REF_WIN_M -> points (string-pulled) or None"""
        vn = self.c.vn; fo = self.fo; m = REF_WIN_M
        x0, x1 = min(a[0], b[0]) - m, max(a[0], b[0]) + m; z0, z1 = min(a[1], b[1]) - m, max(a[1], b[1]) + m
        def opn(p):
            c = (math.floor(p[0]), math.floor(p[1])); best = None
            for dx in range(-4, 5):
                for dz in range(-4, 5):
                    if fo(c[0] + dx + 0.5, c[1] + dz + 0.5):
                        e = dx * dx + dz * dz
                        if best is None or e < best[0]: best = (e, (c[0] + dx, c[1] + dz))
            return best[1] if best else None
        s, g = opn(a), opn(b)
        if s is None or g is None: return None
        blk = {}
        def cost(c):
            q = blk.get(c)
            if q is None:
                if not fo(c[0] + 0.5, c[1] + 0.5): q = -1.0
                else:
                    q = 0.0
                    for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                        if not fo(c[0] + dx + 0.5, c[1] + dz + 0.5): q = 2.0; break
                    if q == 0.0:
                        for r_, w_ in ((2, 1.0), (3, 0.5)):
                            if any(not fo(c[0] + dx * r_ + 0.5, c[1] + dz * r_ + 0.5) for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))): q = w_; break
                blk[c] = q
            return q
        op = [(0.0, s)]; G = {s: 0.0}; prev = {}; n = 0; done = False
        while op:
            _f, c = heapq.heappop(op)
            if c == g: done = True; break
            n += 1
            if n > REF_N: break
            gc = G[c]
            for dx, dz, w in ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)):
                e = (c[0] + dx, c[1] + dz)
                if not (x0 <= e[0] <= x1 and z0 <= e[1] <= z1): continue
                q = cost(e)
                if q < 0.0 or (dx and dz and (cost((c[0] + dx, c[1])) < 0.0 or cost((c[0], c[1] + dz)) < 0.0)): continue
                ng = gc + w * (1.0 + q)
                if ng < G.get(e, 1e18): G[e] = ng; prev[e] = c; heapq.heappush(op, (ng + math.hypot(e[0] - g[0], e[1] - g[1]), e))
        if not done: return None
        pts = [g]
        while pts[-1] in prev: pts.append(prev[pts[-1]])
        pts = [(q[0] + 0.5, q[1] + 0.5) for q in reversed(pts)]
        out = [pts[0]]; k = 0
        while k < len(pts) - 1:
            j = min(len(pts) - 1, k + 14)
            while j > k + 1 and not self.line_wide(pts[k], pts[j], 0.8): j -= 1
            if j == k + 1:
                j = min(len(pts) - 1, k + 8)
                while j > k + 1 and not self.line_fine(pts[k], pts[j]): j -= 1
            out.append(pts[j]); k = j
        return out

    def line_from(self, d, pth, x, z, far=60.0):
        """the line ahead: the foot of the vehicle on its present leg, then the route points (at most ~60 m)"""
        p0 = d["p0"]; q = pth[0]; ux, uz = q[0] - p0[0], q[1] - p0[1]; L2 = ux * ux + uz * uz
        f = 0.0 if L2 < 1e-6 else max(0.0, min(1.0, ((x - p0[0]) * ux + (z - p0[1]) * uz) / L2))
        out = [(p0[0] + ux * f, p0[1] + uz * f)]; acc = 0.0
        for p in pth:
            acc += math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]); out.append(p)
            if acc > far: break
        return out

    @staticmethod
    def along(ln, s):
        for k in range(1, len(ln)):
            ax, az = ln[k - 1]; bx, bz = ln[k]; L = math.hypot(bx - ax, bz - az)
            if s <= L or k == len(ln) - 1:
                f = 1.0 if L < 1e-6 else min(1.0, s / L); ux, uz = ((bx - ax) / L, (bz - az) / L) if L > 1e-6 else (0.0, 0.0)
                return (ax + (bx - ax) * f, az + (bz - az) * f, ux, uz)
            s -= L
        return (ln[-1][0], ln[-1][1], 0.0, 0.0)

    @staticmethod
    def near(ln, x, z):
        """(distance to the line, its direction there as a heading in rad)"""
        b = None
        for k in range(1, len(ln)):
            ax, az = ln[k - 1]; ux, uz = ln[k][0] - ax, ln[k][1] - az; L2 = ux * ux + uz * uz
            if L2 < 1e-6: continue
            f = max(0.0, min(1.0, ((x - ax) * ux + (z - az) * uz) / L2)); e = math.hypot(x - ax - ux * f, z - az - uz * f)
            if b is None or e < b[0] - 1e-6: b = (e, math.atan2(ux, uz))
        return b or (math.hypot(ln[-1][0] - x, ln[-1][1] - z), 0.0)

    # ---- one decision ----
    def plan(self, i, v, st, d, pth, x, z, hull, role, spd, now):
        c = self.c; vn = c.vn; kd, P, hw, front, rear, _g = self.kind(v); h = math.radians(hull)
        self.refine(d, pth, x, z, now); d["key"] = (id(pth), pth[-1])   # (the last leg may have got a new end)
        ln = self.line_from(d, pth, x, z); y = v.get("y") or 0.0; obs = self.obstacles(v, d, x, z, y, hw, now)
        dend = math.hypot(pth[-1][0] - x, pth[-1][1] - z)
        # lane width round the vehicle and a little ahead
        lw = 99.0
        for s in (0.0, 8.0):
            qx, qz, ux, uz = self.along(ln, s)
            l_, r_ = self.span(qx, qz, -uz, ux, 6.0)
            if 0.0 < l_ + r_ < 10.0: lw = min(lw, l_ + r_)
        # meeting traffic in a lane: keep right
        shift = 0.0
        if lw < 10.0 or d.get("meet_until", 0.0) > now:
            for (ox, oz, ovx, ovz) in self.meeting(v, x, z, y, now):
                e_, hd_ = self.near(ln, ox, oz)
                if e_ < MEET_LAT_M and (ovx * math.sin(hd_) + ovz * math.cos(hd_)) < -0.7: d["meet_until"] = now + 2.0; c.ctx.inc("vdrive_meet"); break
            if d.get("meet_until", 0.0) > now and 0.0 < lw < 10.0: shift = min(KEEP_R_M, max(0.0, lw * 0.5 - 0.4))
        if TRAFFIC_ON and lw >= 10.0:   # s8t427: wide ground: one that comes toward us on our line -> to the right as far as there is room
            if d.get("meetw", 0.0) <= now:
                for (ox, oz, ovx, ovz) in self.meeting(v, x, z, y, now):
                    if math.hypot(ovx, ovz) < 1.5: continue
                    e_, hd_ = self.near(ln, ox, oz)
                    if e_ < MEET_LATW_M and (ox - x) * math.sin(h) + (oz - z) * math.cos(h) > 0.0 and (ovx * math.sin(hd_) + ovz * math.cos(hd_)) < -0.7 * math.hypot(ovx, ovz): d["meetw"] = now + 1.0; c.ctx.inc("vdrive_meet_wide"); break
            if d.get("meetw", 0.0) > now:
                rm_ = min((self.span(qx, qz, -uz, ux, 6.0)[1] for qx, qz, ux, uz in (self.along(ln, s_) for s_ in (4.0, 12.0, 20.0))), default=0.0); shift = max(0.0, min(KEEP_RW_M, rm_ - 0.8))
        if d.get("gw") and lw > 9.0: shift = GATE_SIDE_M   # v59z216: it waits before a gate, beside the way out of it
        d.pop("ovt_c", None)
        if OVERTAKE_ON and not shift and not d.get("gw") and lw >= OVT_LW_M:   # s8t447 OVERTAKE (rule at OVERTAKE_ON)
            f_ = d.get("fol"); ot_ = d.get("ovt")
            if ot_ is not None and now - ot_[1] < OVT_KEEP_S: d["ovt_c"] = ot_[0]
            elif f_ is not None and now - f_[1] < 1.0 and d.get("vfree", 0.0) - d.get("vlead", 99.0) >= OVT_DV and d.get("vlead", 99.0) <= OVT_FRAC * d.get("vfree", 0.0): d["ovt_c"] = f_[0]
        zone = None if shift else self.passing(d, ln, obs, hw, now)   # a standing vehicle on the line: the line is shifted past it
        if d.get("ovt_c") is not None:
            if zone is not None and d.get("pass_r") == d["ovt_c"]:
                if d.get("ovt") is None or d["ovt"][0] != d["ovt_c"]: c.ctx.inc("vdrive_overtake")
                d["ovt"] = (d["ovt_c"], now); c.ctx.inc("vdrive_overtake_ticks")
            else: d.pop("ovt", None)
        La = max(LA_MIN, min(LA_MAX, LA_MIN + (LA_T if kd == "car" else LA_T_TRK) * spd)); half = 1.0 if lw < LANE_OK_M + 1.0 else 1.5; tgt = None
        for f, hl in ((1.0, half + 0.8), (0.75, half + 0.8), (0.55, half + 0.4), (0.75, half), (0.5, half), (0.5, 0.0), (0.35, 0.0)):
            qx, qz, ux, uz = self.along(ln, La * f)
            sh_ = shift if shift else (zone[2] if zone is not None and zone[0] <= La * f <= zone[1] else 0.0)
            if sh_: qx += uz * sh_; qz -= ux * sh_   # the right-hand side of the direction of travel (heading grows clockwise: right = (cos, -sin))
            if (self.line_wide((x, z), (qx, qz), hl) if hl else self.line_fine((x, z), (qx, qz))): tgt = (qx, qz); break
        if tgt is None: c.ctx.inc("vdrive_noline"); qx, qz, ux, uz = self.along(ln, max(4.0, La * 0.35)); tgt = (qx, qz)
        D = max(1.0, math.hypot(tgt[0] - x, tgt[1] - z)); e = wrap(math.degrees(math.atan2(tgt[0] - x, tgt[1] - z)) - hull); er = math.radians(e)
        d["e"] = e; d["tgt"] = tgt
        man = d.get("man")
        if man is None and abs(e) > (CAR_MAN_DEG if kd == "car" else TRK_MAN_DEG): man = self.begin(d, kd, P, x, z, h, e, obs, spd, front, rear, now)
        if man is not None:
            man = self.hold(d, kd, P, man, x, z, h, e, obs, spd, front, rear, now)
            if man is not None: return
        d.pop("man", None)
        kmax = P["kmax"]; k0 = max(-kmax, min(kmax, 2.0 * math.sin(max(-1.4, min(1.4, er))) / D)); S = max(6.0, min(ARC_FAR_M if SMOOTH_ON and spd > ARC_FAR_V else 18.0, La + 2.0)); kp = d.get("kap", k0)
        best = None; seen = set(); b0 = False
        for dk in DELTAS:
            k = max(-kmax, min(kmax, k0 + dk)); kk = round(k, 3)
            if kk in seen: continue
            seen.add(kk)
            fr, ex, ez, eh, what, nose = self.arc(x, z, h, k, S, 1, obs, spd, front, hw)
            if dk == 0.0: b0 = what is not None and fr < 10.0
            off, lhd = self.near(ln, ex, ez)
            sc = off + W_HD * abs(wrap(math.degrees(eh - lhd))) / 45.0 + W_KAP * abs(k - kp) * 4.0 + W_NOSE * nose * 0.4
            if what is not None: sc += 6.0 + 2.0 * (S - fr)
            if abs(k) > 1e-3: sc += W_SLOW * max(0.0, spd - (math.sqrt(P["grip"] / abs(k)) if kd == "car" else max(2.8, P["sus"] / abs(k))))   # s8t311: an arc it would have to brake for costs (FACT [V seg311.py]: 11 -> 4 m/s on straight stretches)
            if best is None or sc < best[0]: best = (sc, k, fr, what, self.hit if what == "veh" else None)
            if dk == 0.0 and what is None and off < 1.0 and nose == 0: break   # the pursuit arc is fine
        _sc, kap, fr, what, d["hit"] = best; d["kap"] = kap; d["fr"] = fr; d["what"] = what; d["dodge"] = b0   # dodge: the straight-on arc is blocked near - small steers count
        d["dend"] = dend
        if what is not None and fr < STOP_M + 0.3 and spd < 1.2 and what != "veh":   # nothing forward is open: back off along the best way
            b = self.back(d, kd, P, x, z, h, ln, obs, front, rear, hw, now)
            if b is not None: c.ctx.inc("vdrive_boxed"); return
            if what == "obj": d["objs"] = []; c.ctx.inc("vdrive_obj_drop"); fr = 2.0   # v59z216: no way back either (a slope, a wall): what a feeler / a bump only suspected does not hold it
        # speed
        a = abs(kap); vt = 99.0
        if a > 1e-3: vt = math.sqrt(P["grip"] / a) if kd == "car" else max(2.8, P["sus"] / a)
        lim = "arc"; v0 = vt
        ab = P["brake"]; acc = 0.0
        # v59z216 -> s8t311 CORNERS (FACTS [V round 21:44-21:54, seg311.py: tanks / half-tracks on a route without a fight 5.0-6.0 m/s, dips 11 -> 4 m/s on straight stretches; sim counters:
        # 740 corner / 1128 arc of ~4500 plans under 8 m/s]): a bend was a corner of its own, its radius from the length of the legs beside it (4-6 m legs of the coarse route: 2.5 m), so a chain of
        # small bends read as hairpins. Now the curve of the line itself: the turn between the CORNER_W m before and after each point, that length as the arc's tangents
        if kd == "car":   # (a car's grip carries it through these: the leg rule is faster, drive310.py 10.4 against 10.0 m/s)
            for k in range(1, len(ln) - 1):
                ax, az = ln[k - 1]; bx, bz = ln[k]; cx, cz = ln[k + 1]; acc += math.hypot(bx - ax, bz - az)
                if acc > 45.0: break
                th = abs(wrap(math.degrees(math.atan2(cx - bx, cz - bz) - math.atan2(bx - ax, bz - az))))
                if th < 12.0: continue
                cut = max(2.5, min(8.0, 0.45 * math.hypot(cx - bx, cz - bz), max(3.0, 0.45 * math.hypot(bx - ax, bz - az))))
                vc = max(4.0, math.sqrt(P["grip"] * cut / math.tan(math.radians(min(150.0, th)) / 2.0)))
                vt = min(vt, math.sqrt(vc * vc + 2.0 * ab * max(0.0, acc - cut)))
        else:
            pts = []; s_ = 0.0; end_ = sum(math.hypot(q1[0] - q0[0], q1[1] - q0[1]) for q0, q1 in zip(ln, ln[1:]))
            while s_ <= min(45.0 + CORNER_W, end_): pts.append(self.along(ln, s_)[:2]); s_ += CORNER_STEP
            w_ = int(CORNER_W / CORNER_STEP); hx_, hz_ = math.sin(h), math.cos(h)
            for k in range(1, len(pts) - 1):
                p0, p1, p2 = pts[max(0, k - w_)], pts[k], pts[min(len(pts) - 1, k + w_)]; L0, L1 = math.hypot(p1[0] - p0[0], p1[1] - p0[1]), math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                if L0 < 1.0 or L1 < 1.0: continue
                th = abs(wrap(math.degrees(math.atan2(p2[0] - p1[0], p2[1] - p1[1]) - math.atan2(p1[0] - p0[0], p1[1] - p0[1]))))
                if th < 10.0: continue
                kp_ = math.tan(math.radians(min(150.0, th)) * 0.5) / max(2.5, min(L0, L1) if k > w_ else L1)
                vc = max(3.5, P["sus"] / kp_); acc = k * CORNER_STEP
                vt = min(vt, math.sqrt(vc * vc + 2.0 * ab * max(0.0, acc - CORNER_W)))
        if vt < v0: lim, v0 = "corner", vt
        vt = min(vt, math.sqrt(2.0 * ab * 0.7 * max(0.0, dend - 3.0)) + END_V)
        if vt < v0: lim, v0 = "end", vt
        off0, _h0 = self.near(ln, x, z)
        if SMOOTH_ON and lw < 10.0:   # s8t427 SMOOTHDRIVE: straight in its lane = fast, crooked = LANE_V
            j_ = 0 if lw < LANE_OK_M else 1; q_ = min(1.0, max(abs(e) / LANE_E_DEG, off0 / LANE_OFF_M, abs(kap) / LANE_K)); vf_ = LANE_VF[kd][j_]
            if j_ == 1 and lw < 7.0: vf_ = min(vf_, LANE_VF[kd][0] + (vf_ - LANE_VF[kd][0]) * (lw - LANE_OK_M) / (7.0 - LANE_OK_M))
            vt = min(vt, vf_ + (LANE_V[j_] - vf_) * q_)
        elif lw < LANE_OK_M: vt = min(vt, LANE_V[0])
        elif lw < 10.0: vt = min(vt, LANE_V[1])
        if vt < v0: lim, v0 = "lane", vt
        abh = (BRAKE_H[kd] if what != "veh" else 3.0) if SMOOTH_ON else ab
        if what is not None: vt = min(vt, max(1.2 if what != "veh" and fr > 0.8 else 0.0, math.sqrt(2.0 * abh * max(0.0, fr - STOP_M))))
        if vt < v0: lim, v0 = "ahead_" + what, vt
        d["vfree"] = vt   # s8t447 OVERTAKE: our speed with nobody ahead
        ld = self.lead(v, ln, x, z, y, h, hw, front, spd, now, d) if TRAFFIC_ON else None
        if ld is not None and ld < vt: vt = ld; lim, v0 = "lead", vt; c.ctx.inc("vdrive_lead")
        if self.lb is not None:   # s8t435 LANEBOOK (rules at brainlib/lanebook.py): one record per one-lane stretch, the place in the queue kept
            g = self.lb.next(v, d, pth, x, z, now, GATE_NEAR_M, GATE_W); d["gw"] = False
            if g is not None and not self.lb.go(v, d, g, now, GATE_STOP_M, GATE_PAIR_M, GATE_MAX_S, GATE_OFF_S):
                vt = min(vt, math.sqrt(2.0 * abh * max(0.0, g[2] - GATE_STOP_M))); d["gw"] = True
        else:
            g = self.gate(d, ln, now, x, z); d["gw"] = False
            if g is not None and not self.right_of_way(v, d, g, spd, now):
                vt = min(vt, math.sqrt(2.0 * abh * max(0.0, g[0] - GATE_STOP_M))); d["gw"] = True
        if off0 > 4.0 and not (SMOOTH_ON and what is None and lw >= 10.0 and abs(e) < 30.0): vt = min(vt, 8.0)
        if vt < v0: lim = "gate" if d["gw"] else "off"
        c.ctx.inc("vdrive_plans")
        if vt < 8.0: c.ctx.inc("vdrive_lim_" + lim + ("" if kd == "car" else "_t"))
        if SMOOTH_ON and what is None and not d["gw"] and lim not in ("end", "lead") and now - d.get("vt_t", -1e9) < 0.5 and vt < d.get("vt", 0.0):   # no drop steeper than the brakes
            vt = max(vt, min(d["vt"], spd + 1.0) - ab * (now - d["vt_t"]))
        d["vt_t"] = now; d["lim"] = lim; d["open"] = lw >= 10.0 and what is None and off0 < 2.5
        d["vt"] = max(0.0, vt); d["lw"] = lw; st["narrow"] = lw < 10.0

    def lead(self, v, ln, x, z, y, h, hw, front, spd, now, d):
        """the speed that keeps the distance to the vehicle ahead that drives our way on our line (s8t427 TRAFFIC), or None; one that stops is waited for
        FOLLOW_WAIT_S before it is passed"""
        c = self.c; best = None; sn, cs = math.sin(h), math.cos(h); br_ = None; f_ = d.get("fol")
        for r_, ov in c.veh.v.items():
            sl_ = (ov.get("speed") or 0.0) < 1.0
            if r_ == v["root"] or ov.get("x") is None or (sl_ and (f_ is None or f_[0] != r_ or now - f_[1] > FOLLOW_WAIT_S)) or ov.get("vtype") in PLANE_VT or "eli" in str(ov.get("vtype")) or not c.veh.alive(ov): continue
            if OVERTAKE_ON and d.get("ovt") is not None and d["ovt"][0] == r_ and now - d["ovt"][1] < OVT_KEEP_S: continue   # s8t447 OVERTAKE: being passed
            if abs(ov["x"] - x) > FOLLOW_LOOK_M or abs(ov["z"] - z) > FOLLOW_LOOK_M or self.off_level(ov, x, z, y) or (hasattr(c, "other_level") and c.other_level(v, ov)): continue
            ox, oz, _fx, _fz = self.pos(ov); dx, dz = ox - x, oz - z; t = dx * sn + dz * cs
            if t <= 1.0: continue
            fp = (c.vdata.get((ov.get("name") or "").lower()) or {}).get("footprint") or (-1.5, 1.5, -3.2, 3.2); e_, hd_ = self.near(ln, ox, oz)
            if min(e_, abs(dx * cs - dz * sn)) > hw + max(abs(fp[0]), abs(fp[1])) + 0.4: continue
            vx, vz = ov.get("vx") or 0.0, ov.get("vz") or 0.0; vl = vx * math.sin(hd_) + vz * math.cos(hd_)
            if sl_: vl = 0.0
            elif vl < 0.7 * math.hypot(vx, vz): continue   # not our way
            gap = math.hypot(dx, dz) - front - max(0.5, -fp[2]); w = max(0.8 * vl if gap > 3.0 else 0.0, vl + FOLLOW_K * (gap - FOLLOW_M - FOLLOW_S * spd))
            if best is None or w < best: best = w; br_ = None if sl_ else r_; bv_ = vl
        if br_ is not None: d["fol"] = (br_, now); d["vlead"] = bv_
        return best

    def passing(self, d, ln, obs, hw, now):
        """(from m, to m along the line, shift to the right) past the first standing / slow vehicle or object on the line within PASS_M, or None: the smaller
        shift whose strip beside it is open on the 1 m map"""
        vn = self.c.vn; acc = 0.0; best = None
        for k in range(1, len(ln)):
            ax, az = ln[k - 1]; bx, bz = ln[k]; L = math.hypot(bx - ax, bz - az)
            if L < 1e-3: continue
            ux, uz = (bx - ax) / L, (bz - az) / L
            for (ox, oz, ohs, ohc, ow, ol, ovx, ovz, r_) in obs:
                oc_ = r_ is not None and r_ == d.get("ovt_c")   # s8t447 OVERTAKE: the slower one we pass counts as standing, also while beside us
                if math.hypot(ovx, ovz) > 2.0 and not oc_: continue
                dx, dz = ox - ax, oz - az; t = dx * ux + dz * uz; lo = dx * uz - dz * ux   # + = right of the line
                if not (-2.0 <= t <= L + 2.0): continue
                cs = abs(ohs * ux + ohc * uz); sn = abs(ohs * uz - ohc * ux); ce = ow * cs + ol * sn; le = ow * sn + ol * cs   # its half extent across / along the line (our half width is in it)
                if abs(lo) >= ce: continue
                s = acc + t
                if (s < 1.0 and not (oc_ and s > -(le + 6.0))) or s > PASS_M: continue
                if best is None or s < best[0]: best = (s, lo, ce, le, ux, uz, ax + ux * t, az + uz * t, r_)
            acc += L
            if acc > PASS_M: break
        if best is None: d.pop("pass", None); d.pop("pass_r", None); return None
        s, lo, ce, le, ux, uz, px, pz, rt_ = best; opt = []
        if rt_ is not None:   # s8t425 PLANEHULL: a plane is several boxes - the shift must clear all of them (tail, wing, nose)
            a0 = a1 = lo; a0, a1 = lo - ce, lo + ce; s0, s1 = -le, le; n_ = 0
            for (ox, oz, ohs, ohc, ow, ol, _vx, _vz, r_) in obs:
                if r_ != rt_: continue
                n_ += 1; dx, dz = ox - px, oz - pz; t = dx * ux + dz * uz; l_ = dx * uz - dz * ux
                cs = abs(ohs * ux + ohc * uz); sn = abs(ohs * uz - ohc * ux); c_ = ow * cs + ol * sn; e_ = ow * sn + ol * cs
                a0, a1, s0, s1 = min(a0, l_ - c_), max(a1, l_ + c_), min(s0, t - e_), max(s1, t + e_)
            if n_ > 1: m_ = (s0 + s1) * 0.5; lo, ce, le = (a0 + a1) * 0.5, (a1 - a0) * 0.5, (s1 - s0) * 0.5; px += ux * m_; pz += uz * m_; s += m_
        for sg in (1.0, -1.0):
            sh = lo + sg * (ce + 0.3)
            if abs(sh) > PASS_SHIFT_M: continue
            if all(self.fo(px + ux * a + uz * sh, pz + uz * a - ux * sh) for a in (-le - 2.0, -le * 0.5, 0.0, le * 0.5, le + 1.0)): opt.append((abs(sh) + (0.0 if d.get("pass") in (None, sg) else 1.5), sh, sg))
        if not opt: self.c.ctx.inc("vdrive_pass_none"); return None
        _c, sh, sg = min(opt); d["pass"] = sg; d["pass_r"] = rt_; self.c.ctx.inc("vdrive_pass")
        return (max(0.0, s - le - 9.0), s + le + 2.0, sh)

    def gate(self, d, ln, now, x, z):
        """(from m, to m along the line, mid x, mid z, direction) of the next stretch within GATE_LOOK_M too narrow for two vehicles, or None (looked up every 0.5 s)"""
        g = d.get("gate")
        if g is not None and now - g[0] < 0.5 and g[1] == d.get("key"):
            q = g[2]; mv = math.hypot(x - g[3], z - g[4])
            return None if q is None else (max(0.0, q[0] - mv), q[1] - mv) + q[2:]
        run = None; s = 0.0; end = min(GATE_LOOK_M, sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(ln, ln[1:])))
        while s <= end:
            qx, qz, ux, uz = self.along(ln, s); l_, r_ = self.span(qx, qz, -uz, ux, GATE_W)
            if l_ + r_ < GATE_W:
                if run is None: run = [s, s, qx, qz, qx, qz, l_ + r_]
                else: run[1], run[4], run[5] = s, qx, qz; run[6] = min(run[6], l_ + r_)
            elif run is not None and s - run[1] > 4.0: break
            s += 2.0
        q = None
        if run is not None:
            ux, uz = run[4] - run[2], run[5] - run[3]; L = math.hypot(ux, uz)
            if L < 1.0: _x, _z, ux, uz = self.along(ln, run[0]); L = 1.0
            q = (run[0], run[1], (run[2] + run[4]) * 0.5, (run[3] + run[5]) * 0.5, ux / L, uz / L, (run[2], run[3]), (run[4], run[5]), run[6])
        d["gate"] = (now, d.get("key"), q, x, z); return q
    def right_of_way(self, v, d, g, spd, now):
        """False while the narrow stretch g is another direction's: a vehicle comes through it against us, or one that came near it before us wants to (its own route, brain-driven)"""
        c = self.c; s0, s1, mx, mz, ux, uz, A, E, wid = g; hw0 = self.kind(v)[2]; me = str(v["root"])
        if s0 > GATE_NEAR_M: return True
        if now - d.get("ga_t", -1e9) > 4.0: d["ga"] = now; d.pop("gate_t0", None); d.pop("gate_off", None)   # came near a narrow stretch (a wait at an earlier one is over)
        d["ga_t"] = now; t_me = d["ga"]
        if s0 <= 2.0: return True   # in it already
        if now < d.get("gate_off", 0.0): return True
        why = None; same_in = False; first = None; ax, az = A; ex, ez = E[0] - ax, E[1] - az; L2 = ex * ex + ez * ez
        for r_, ov in c.veh.v.items():
            if r_ == v["root"] or not c.veh.alive(ov) or abs(ov["x"] - mx) > 90.0 or abs(ov["z"] - mz) > 90.0: continue
            if hasattr(c, "other_level") and c.other_level(v, ov): c.ctx.inc("vdrive_gate_level"); continue   # s8t424 DECKLEVEL (crew.DECKLEVEL_ON): under / on a deck - not this stretch's traffic
            drv = c.driver_of(ov); sp = ov.get("speed") or 0.0
            if drv is None and sp < 0.5: continue   # (a parked one is an obstacle: passing())
            s_ = (c.vs.get(r_) or {}) if hasattr(c, "vs") else {}
            if not ov.get("mobile", True) or (sp < 0.5 and not (s_.get("path") or s_.get("job"))): continue   # a manned gun, a crewed vehicle that stands with no route: no traffic
            if wid >= hw0 + self.kind(ov)[2] + GATE_PAIR_M: continue   # the two fit past each other
            ox, oz, fx, fz = self.pos(ov); al = fx * ux + fz * uz
            f = 0.0 if L2 < 1e-6 else max(0.0, min(1.0, ((ox - ax) * ex + (oz - az) * ez) / L2)); off = math.hypot(ox - ax - ex * f, oz - az - ez * f)
            if off < 4.0:   # in it
                if al > 0.3: same_in = same_in or sp > 0.5
                else: why = ov
                continue
            p_ = (c.vs.get(r_) or {}).get("path") if hasattr(c, "vs") else None
            if not p_: continue
            vd_ = (c.vs.get(r_) or {}).get("vd") or {}; t_o = vd_.get("ga")
            if t_o is None or now - vd_.get("ga_t", -1e9) > 4.0: continue   # not near a narrow stretch
            e_, hd_ = self.near([(ox, oz)] + list(p_[:8]), mx, mz)
            if e_ > 3.5 or math.sin(hd_) * ux + math.cos(hd_) * uz > -0.3: continue   # not through here, or our way
            if t_o < t_me - 0.05 or (abs(t_o - t_me) <= 0.05 and str(r_) < me):
                if first is None or t_o < first[0]: first = (t_o, ov)
        if why is None and first is not None and s0 > 4.0 and not (same_in and now - first[0] < GATE_FAIR_S): why = first[1]
        d["gate_by"] = why["root"] if why is not None else None   # s8t429 PULLOFF (giveway.mouth)
        if why is None: d.pop("gate_t0", None); return True   # v59z219: the s8t311 review's sticky way (gate_go) is out again - bridge traffic 24.4 -> 34.5 s, jams 12 -> 61 with it
        t0 = d.get("gate_t0")
        if t0 is None: d["gate_t0"] = now; c.ctx.inc("vdrive_gate")
        elif now - t0 > GATE_MAX_S: d["gate_off"] = now + GATE_OFF_S; d.pop("gate_t0", None); c.ctx.inc("vdrive_gate_max"); return True
        c.ctx.inc("vdrive_gate_wait"); return False

    def meeting(self, v, x, z, y, now):
        out = []; c = self.c
        for r_, ov in c.veh.v.items():
            if r_ == v["root"] or not c.veh.alive(ov): continue
            dx, dz = ov["x"] - x, ov["z"] - z
            if abs(dx) > MEET_M or abs(dz) > MEET_M or self.off_level(ov, x, z, y, 5.0) or c.driver_of(ov) is None: continue
            sp = ov.get("speed") or 0.0; n_ = math.hypot(ov.get("fx") or 0.0, ov.get("fz") or 1.0) or 1.0
            vx, vz = (ov.get("vx") or 0.0, ov.get("vz") or 0.0) if sp > 1.0 else ((ov.get("fx") or 0.0) / n_, (ov.get("fz") or 1.0) / n_)   # standing: it counts as heading where it faces
            out.append((ov["x"], ov["z"], vx, vz))
        return out

    def held(self, st):
        """it waits on purpose (a vehicle in the way, the route's end): no stuck"""
        d = st.get("vd") or {}
        return d.get("man") is None and (((d.get("what") == "veh" or d.get("lim") == "lead") and d.get("vt", 9.0) < 0.6) or d.get("dend", 99.0) < 5.0 or bool(d.get("gw")))

    def jam(self, i, v, st, d, x, z, hull, now):
        """held by another vehicle: one that moves is waited for; after WAIT_VEH_S of standing the one of two brain-driven vehicles with the lower root (an
        empty / human / native one: we) backs off and the route is planned again round the other (its footprint costs DYN_EXTRA); -> True while backing"""
        c = self.c; r_ = d.get("hit"); ov = c.veh.v.get(r_) if r_ else None
        j = d.get("jam")
        if j is None or j[0] != r_ or now - j[2] > 1.0: d["jam"] = [r_, now, now]; return False
        j[2] = now
        if now - j[1] < WAIT_VEH_S: return False
        if WRECKWALL_ON and ov is not None and not c.veh.alive(ov):   # s8t472 WRECKWALL: round it once (the jam's back-off + new route below), then wait until it is gone
            if d.get("wreck_try") == r_:
                c.ctx.inc("vdrive_wreck_wait"); d["jam"] = [r_, now, now]
                if now - d.get("wreck_log", -1e9) > 10.0: d["wreck_log"] = now; c.ctx.log(f"VWRECK {v.get('name')} at ({x:.0f},{z:.0f}): the {ov.get('name')} wreck at ({ov['x']:.0f},{ov['z']:.0f}) still blocks the way after a new route - waits until it is gone")
                return False
            d["wreck_try"] = r_; c.ctx.inc("vdrive_wreck_round"); c.ctx.log(f"VWRECK {v.get('name')} at ({x:.0f},{z:.0f}): the {ov.get('name')} wreck at ({ov['x']:.0f},{ov['z']:.0f}) blocks the way - backs off, new route round it")
        od = c.driver_of(ov) if ov is not None else None; ours = od is not None and c.ctx.bots.get(od) is not None; n = d.get("jam_n", 0)
        if JAMTHERE_ON and ov is not None and n >= 1 and now - d.get("jam_t", -1e9) < 60.0 and (ov.get("speed") or 0.0) < 0.3 and st.get("path"):   # s8t490 JAMTHERE
            g_ = st["path"][-1]; dg_ = math.hypot(g_[0] - x, g_[1] - z)
            if dg_ < JAM_THERE_M and math.hypot(g_[0] - ov["x"], g_[1] - ov["z"]) < dg_ + 2.0: d["jam"] = [r_, now, now]; c.ctx.inc("vdrive_jam_there"); return False
        if ov is not None and od is None and (ov.get("speed") or 0.0) < 1.0 and occupied(ov) and hasattr(c, "wheel_call") and c.wheel_call(ov, v, i, now): c.ctx.inc("wheelcall_wait"); return False   # s8t435 WHEELCALL (rule at crew.WHEELCALL_ON): our men sit in it, nobody at the wheel
        gw_ = getattr(c, "gvw", None)
        if gw_ is not None and ours and (ov.get("speed") or 0.0) < 1.0:   # s8t429 PULLOFF (rules at brainlib/giveway.py)
            q_ = gw_.meet(i, v, st, d, ov, od, x, z, hull, now - j[1], now)
            if q_ == "wait": d["jam"] = [r_, now, now]; return False
            if q_ == "go": return False
        # s8t425 JAMMUTUAL (FACT [V bf42brain.log 19:40:48-19:41:11]: T34-85 (1437,1688) hd 175 and T54 (1441,1685) hd -131, leaving their spawns together, stood
        # nose to flank 10 s at a time - each took the other for the next one of a queue, WAIT_QUEUE_S): when the other is held by us it is no queue - the
        # one with the lower root backs off after WAIT_VEH_S as in any jam. Switch jammutual
        d2_ = (c.vs.get(r_) or {}).get("vd") or {} if ours and hasattr(c, "vs") else {}
        mut_ = JAMMUTUAL_ON and d2_.get("what") == "veh" and d2_.get("hit") == v["root"] and (ov.get("speed") or 0.0) < 0.5
        if mut_: c.ctx.inc("vdrive_jam_mutual")
        if ours and not mut_ and now - j[1] < WAIT_QUEUE_S:   # the same way: a queue waits (it drives on when the one in front does)
            _x, _z, fx, fz = self.pos(ov); hr = math.radians(hull)
            ah_ = not QUEUEAHEAD_ON or ((_x - x) * math.sin(hr) + (_z - z) * math.cos(hr)) * (-1.0 if st.get("cmd_thr", 0.0) < 0.0 else 1.0) > 0.0   # s8t462 QUEUEAHEAD
            if fx * math.sin(hr) + fz * math.cos(hr) > 0.3:
                if ah_: c.ctx.inc("vdrive_queue"); return False
                c.ctx.inc("vdrive_queue_behind")
        if ov is not None and ours and (ov.get("speed") or 0.0) > 1.0 and now - j[1] < 6.0: return False
        if ours and str(v["root"]) > str(ov["root"]) and now - j[1] < 4.0 + 2.0 * (n % 2): c.ctx.inc("vdrive_jam_wait"); return False
        kd, P, hw, front, rear, _g = self.kind(v); obs_ = self.obstacles(v, d, x, z, v.get("y") or 0.0, hw, now); sr = self.arc(x, z, math.radians(hull), 0.0, 8.0 if n < 1 else 12.0, -1, obs_, 2.0, rear)[0]
        out_ = None; st2 = c.vs.get(r_) if hasattr(c, "vs") else None
        if ours and 0.0 < d.get("lw", 99.0) < 10.0 and (st2 is None or st2.get("path") or st2.get("job")):   # v59z216: nose to nose in a lane: the one with the shorter (and free) way back out of it backs all the way out
            mine, his = self.way_out(v, x, z, hull, obs_, rear), None
            if st2 is not None:
                ox, oz, fx, fz = self.pos(ov); kd2, _P2, hw2, _f2, rear2, _g2 = self.kind(ov); d2 = st2.get("vd") or {}
                self.map_(hw2); his = self.way_out(ov, ox, oz, math.degrees(math.atan2(fx, fz)), self.obstacles(ov, d2, ox, oz, ov.get("y") or 0.0, hw2, now), rear2); self.map_(hw)
            if mine is not None and (his is None or mine < his - 0.5 or (abs(mine - his) <= 0.5 and str(v["root"]) < str(ov["root"]))): out_ = mine
            elif his is not None and n < 3:   # the other one backs out - waited for 8 s at most
                w_ = d.get("jam_w")
                if w_ is None or w_[0] != r_ or now - w_[2] > 8.0: w_ = d["jam_w"] = [r_, now, now]
                w_[2] = now
                if now - w_[1] < 8.0: c.ctx.inc("vdrive_jam_wait"); d["jam"] = [r_, now, now]; return False
        if now - d.get("jam_t", -1e9) > 60.0: n = 0
        d["jam"] = None; d["jam_n"] = n + 1; d["jam_t"] = now; c.ctx.inc("vdrive_jam")
        if RCLEAR_HOOK and ov is not None and od is None and not occupied(ov) and n + 1 >= RCLEAR_JAM_N and hasattr(c, "rclear_ask"):   # s8t333: an empty vehicle in the way -> a man drives it off
            try: c.rclear_ask(i, v, ov, x, z, hull, now)
            except Exception as e_:
                c.ctx.inc("rclear_exc")
                if c.ctx.stats["rclear_exc"] <= 3: c.ctx.log(f"RCLEAR exception (ask) {e_!r}")
        if out_ is not None:
            c.ctx.inc("vdrive_jam_out"); d["gate_t0"] = now - 4.0; d["ga"] = now; d["ga_t"] = now; st["back_until"] = now + min(7.0, 0.8 + out_ / 3.0); e_ = (d["lbl"]["q"].get(v["root"]) if d.get("lbl") is not None else None) or {}; e_["t"] = now; st["back_dir"] = -1.0; st["back_steer"] = 0.0; st["back_force"] = True
            if c.ctx.stats["vdrive_jam"] <= 60: c.ctx.log(f"VJAM bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f}: {(ov or {}).get('name')} comes the other way in a lane - backs out of it ({out_:.0f} m)")
            return True
        ph_ = c.plane_held(v, ov, now) if ov is not None and hasattr(c, "plane_held") else 0   # s8t437 PLANERING (rules at crew.PLANERING_ON)
        if self.wedged(i, v, st, d, x, z, hull, now, ov, ours, ph_, n, sr): return False
        if ph_ >= 2 and sr > 4.0: st["back_until"] = now + min(0.8 + sr / 3.0, 1.6 + 0.9 * (ph_ - 1), 4.0); st["back_dir"] = -1.0; st["back_steer"] = 0.0; st["back_force"] = True
        elif sr >= 2.0: st["back_until"] = now + (1.6 if sr > 4.0 else 1.0); st["back_dir"] = -1.0; st["back_steer"] = 0.0; st["back_force"] = True   # (the way back was checked here)
        st["path"] = None; st["job"] = None; st["goal"] = None
        if c.ctx.stats["vdrive_jam"] <= 60: c.ctx.log(f"VJAM bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f}: {(ov or {}).get('name', 'object')} in the way {now - (j[1]):.0f} s - {'backs off, ' if sr >= 2.0 else ''}new route")
        return sr >= 2.0

    def wedged(self, i, v, st, d, x, z, hull, now, ov, ours, ph, n, sr):
        """s8t437 PLANERING (4): held for the second time by something that stands (nobody of ours drives it) with no room straight back, or for the third time
        by the same plane -> the search for a chain of clear moves (brainlib/escape.py) takes over -> True. FACT [V bench srbench.py]: a tank between the
        wing and the fuselage of the parked SR71 asked for 'a new route' every 2 s for 60 s: 0 m ahead, < 2 m behind, no other rule ever moved it"""
        c = self.c; esc = getattr(c, "esc", None)
        if ph <= 0 and not getattr(c, "planering_on", False): return False
        if esc is None or st.get("wayout") is not None or ov is None or ours or (ov.get("speed") or 0.0) > 0.5 or n < 1 or not (sr < 2.0 or ph >= 3): return False
        try: ok = esc.begin(i, v, st, x, z, hull, 1.0, now, n + 1)
        except Exception as e_:
            st.pop("wayout", None); c.ctx.inc("esc_exc")
            if c.ctx.stats["esc_exc"] <= 3: c.ctx.log(f"ESCAPE exception {e_!r}")
            return False
        if ok:
            c.ctx.inc("vdrive_wedged")
            if c.ctx.stats["vdrive_wedged"] <= 40: c.ctx.log(f"VJAM bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f}: {ov.get('name')} in the way again, {sr:.0f} m free behind - looks for a chain of clear moves")
        return ok

    def way_out(self, v, x, z, hull, obs, rear):
        """metres straight back to where the lane round the vehicle opens (+ 5), None = not free that far (30 m at most)"""
        h = math.radians(hull); sh, ch = math.sin(h), math.cos(h); m = None
        for q in range(0, 27):
            px, pz = x - sh * q, z - ch * q; l_, r_ = self.span(px, pz, ch, -sh, 10.0)
            if l_ + r_ > 10.0: m = q + 5.0; break
        if m is None: return None
        return m if self.arc(x, z, h, 0.0, m + 1.0, -1, obs, 2.0, rear)[0] >= m - 1.0 else None
    def loop(self, i, v, st, d, pth, x, z, hull, role, now):
        """no way gained: within LOOP_M for LOOP_S while driving (USER pic 1: a jeep 'sat in and around this spot for a long time') -> the route's cell ahead gets a
        stuck event and the whole route is planned again; a second time here it backs off first; a third time a jeep's / half-track's crew gets out"""
        c = self.c; a = d.get("anc")
        if a is None or now - a[3] > 1.0 or math.hypot(x - a[1], z - a[2]) > LOOP_M: d["anc"] = [now, x, z, now]; return False
        if math.hypot(pth[-1][0] - x, pth[-1][1] - z) < 15.0: a[0] += now - a[3]   # at its goal (an escort's spot that moves about): no loop
        elif self.held(st) and not (d.get("jam_n", 0) >= 3 and now - d.get("jam_t", -1e9) < 60.0): a[0] += now - a[3]   # waiting on purpose does not count (the third jam in a minute does)
        a[3] = now
        # s8t506 SLOWLOOP. FACT [V audit, four Amiens rounds]: 12 m in 18 s is 0.67 m/s; the Ger77er drives 0.69 m/s on the flat: 49 false alarms, each one a new route (west, east, west, east) and a 'blocked' cell: 1594 vehicle-seconds for
        # 193 m. RULE [D] (switch slowloop): a slow vehicle gets the time it needs (slowmove.slow_k, as in escape.py)
        h_ = getattr(c, "hill", None); ls_ = LOOP_S * (_slow500.slow_k(h_.flat(v.get("name"))) if SLOWLOOP_ON and h_ is not None else 1.0)
        if now - a[0] < ls_: return False
        d["anc"] = [now, x, z, now]; ls = d.get("loop"); n = ls[2] + 1 if ls is not None and math.hypot(x - ls[0], z - ls[1]) < 20.0 else 1; d["loop"] = (x, z, n)
        ln = self.line_from(d, pth, x, z); qx, qz, _u, _w = self.along(ln, 6.0); k = c.vn.k(qx, qz)
        if k is not None and d.get("what") != "veh" and now - d.get("jam_t", -1e9) > 30.0: c.vn.note_stuck(k)   # (traffic is no wall)
        c.ctx.inc("vdrive_loop")
        if c.ctx.stats["vdrive_loop"] <= 120: c.ctx.log(f"VLOOP bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f}: no way gained in {ls_:.0f} s (#{n} here, why {st.get('why')}, next point ({pth[0][0]:.0f},{pth[0][1]:.0f}), {len(pth)} points) - "
                                               + ("new route" if n == 1 else "backs off, new route" if n == 2 or role not in ("jeep", "apc") else "the crew gets out"))
        vj_ = RCLEAR_HOOK and d.get("jam_n", 0) >= 2 and now - d.get("jam_t", -1e9) < 60.0   # s8t333: held by vehicles (traffic / an empty one a man is sent to move) - no VABANDON
        vj_ = vj_ and (n < 4 or (hasattr(c, "rclear_by") and c.rclear_by(v)))   # review [4]: from the 4th loop only while a road-clear job runs for it
        if vj_ and n >= 3 and role in ("jeep", "apc"): c.ctx.inc("vdrive_loop_noabandon")
        if n >= 3 and role in ("jeep", "apc") and not vj_: st["stuck_xz"] = (x, z); st["stuck_nl"] = 99   # crew.drive: VABANDON
        elif n >= 2: st["back_until"] = now + 3.0; st["back_dir"] = -1.0 if n % 2 == 0 else 1.0; st["back_steer"] = 0.0; st["back_force"] = True
        d.pop("man", None); st["path"] = None; st["job"] = None; st["goal"] = None
        return True

    def room(self, x, z, r):
        """the 1 m map is open all round at r (a hull of that radius, less the map's 1.5 m growth, can turn on the spot)"""
        fo = self.fo
        for q in range(12):
            a = q * 0.5236
            if not fo(x + r * math.sin(a), z + r * math.cos(a)): return False
        return True
    def out(self, x, z, h, obs, front, rear, r):
        """(direction, metres) to the nearest place straight ahead / behind where the hull can turn, or None"""
        best = None; sh, ch = math.sin(h), math.cos(h)
        for sg, ext in ((1, front), (-1, rear)):
            fr = self.arc(x, z, h, 0.0, OUT_M, sg, obs, 2.0, ext)[0]
            for q in range(1, int(fr) + 1):
                if self.room(x + sh * q * sg, z + ch * q * sg, r):
                    if best is None or q < best[1]: best = (sg, float(q))
                    break
        return best

    # ---- manoeuvres: turns too tight for an arc ----
    def in_circle(self, d, x, z, h, sg, R):
        """s8t476 MANCIRCLE: the steer target lies inside the full-lock circle (radius R) on side sg (+ = right; heading grows clockwise: right = (cos, -sin))"""
        tg = d.get("tgt")
        if tg is None: return False
        cx, cz = x + math.cos(h) * R * sg, z - math.sin(h) * R * sg
        return math.hypot(tg[0] - cx, tg[1] - cz) < R * MANCIRCLE_F
    def begin(self, d, kd, P, x, z, h, e, obs, spd, front, rear, now, force_rev=False):
        sg = 1.0 if e > 0 else -1.0
        if kd != "track" and LANETURN_ON and not force_rev:   # s8t476 LANETURN: no room to turn here (a bridge deck, a gap) - straight out first, as a tracked hull
            r_ = max(1.0, max(front, rear) - 1.0)
            if not self.room(x, z, r_):
                o_ = self.out(x, z, h, obs, front, rear, r_)
                if o_ is not None:
                    d["man"] = m = dict(t="S", sg=sg, t0=now, tb=now, x0=x, z0=z, n=0, g=float(o_[0]), dist=o_[1] + 1.0); self.c.ctx.inc("vdrive_man_S"); self.c.ctx.inc("vdrive_laneturn"); return m
        if kd != "track":
            mk = MAN_K[kd] * min(1.15, P["g"]); R = 1.0 / mk; need = min(14.0, R * math.radians(min(180.0, abs(e) - MAN_END_DEG * 0.5)))
            sf = self.arc(x, z, h, sg * mk, max(3.0, need), 1, obs, 3.0, front)[0]
            sr = self.arc(x, z, h, sg * mk * 0.9, 8.0, -1, obs, 2.0, rear)[0]
            if not force_rev and sf < need - 1.3 and sf < 4.0 and sr < 4.0:
                r = max(1.0, max(front, rear) - 1.0); o_ = None if self.room(x, z, r) else self.out(x, z, h, obs, front, rear, r)
                if o_ is not None:
                    d["man"] = m = dict(t="S", sg=sg, t0=now, tb=now, x0=x, z0=z, n=0, g=float(o_[0]), dist=o_[1] + 1.0); self.c.ctx.inc("vdrive_man_S"); return m
            if not force_rev and (sf >= need - 1.3 or (sf > 3.5 and sf >= sr)): t_ = "F"
            elif sr > 1.5 or (force_rev and sr >= 1.0): t_ = "R"
            else: t_ = "F" if not force_rev else "R"
            if MANCIRCLE_ON and t_ == "F" and sr > 1.5 and self.in_circle(d, x, z, h, sg, R): t_ = "R"; self.c.ctx.inc("vdrive_mancircle")   # s8t476
            d["man"] = m = dict(t=t_, sg=sg, t0=now, tb=now, x0=x, z0=z, n=0)
        else:
            if not force_rev:
                R = 7.0; need = R * math.radians(min(150.0, abs(e) - 20.0))
                fr = self.arc(x, z, h, sg / R, need, 1, obs, 3.0, front)
                if abs(e) < 150.0 and fr[4] is None and fr[5] <= 1: d["man"] = m = dict(t="A", sg=sg, t0=now, tb=now, x0=x, z0=z, n=0, R=R); return m
                r = max(1.0, max(front, rear) - 1.0)
                if not self.room(x, z, r):   # no room to turn here (a gap, a bridge, beside a wall): straight to where there is
                    o_ = self.out(x, z, h, obs, front, rear, r)
                    if o_ is not None:
                        d["man"] = m = dict(t="S", sg=sg, t0=now, tb=now, x0=x, z0=z, n=0, g=float(o_[0]), dist=o_[1] + 0.5); self.c.ctx.inc("vdrive_man_S"); return m
            sr = self.arc(x, z, h, 0.0, 4.0, -1, obs, 2.0, rear)[0]; sf = self.arc(x, z, h, 0.0, 3.0, 1, obs, 2.0, front)[0]
            g = -1.0 if (force_rev or (sf < 1.5 and sr > sf)) else 1.0
            d["man"] = m = dict(t="B" if force_rev else "P", sg=sg, t0=now, tb=now, x0=x, z0=z, n=0, g=g, e0=abs(e))
        self.c.ctx.inc("vdrive_man_" + m["t"]); return m

    def back(self, d, kd, P, x, z, h, ln, obs, front, rear, hw, now):
        """nothing forward is open: the back-off (straight or turning, 3 or 6 m) after which an arc forward goes farthest along the line; one already tried here within 15 s
        counts less"""
        best = None; tried = d.setdefault("backs", []); tried[:] = [q for q in tried if now - q[0] < 15.0 and math.hypot(x - q[1], z - q[2]) < 8.0]
        for kr in (0.0, 0.13, -0.13):
            for S in (3.0, 6.0):
                fr, bx, bz, bh, what, _n = self.arc(x, z, h, kr, S, -1, obs, 2.0, rear, hw)
                if fr < S - 0.7: continue
                for kf in (0.0, 0.06, -0.06, 0.13, -0.13):
                    ff, fx, fz, fh, fw, nose = self.arc(bx, bz, bh, kf, 12.0, 1, obs, 3.0, front, hw); off, lhd = self.near(ln, fx, fz)
                    sc = -ff + 0.8 * off + 1.0 * abs(wrap(math.degrees(fh - lhd))) / 45.0 + 0.2 * S + 0.3 * nose + 4.0 * sum(1 for q in tried if q[3] == kr and q[4] == S)
                    if best is None or sc < best[0]: best = (sc, kr, S)
        if best is None:
            fr = self.arc(x, z, h, 0.0, 4.0, -1, obs, 2.0, rear, hw)[0]
            if fr < 1.0: return None
            best = (0.0, 0.0, max(1.5, fr - 0.5))
        tried.append((now, x, z, best[1], best[2]))
        d["man"] = m = dict(t="B", sg=1.0, t0=now, tb=now, x0=x, z0=z, n=0, g=-1.0, e0=0.0, k=best[1], dist=best[2]); self.c.ctx.inc("vdrive_man_B"); return m

    def hold(self, d, kd, P, m, x, z, h, e, obs, spd, front, rear, now):
        """continues the manoeuvre m -> m, or None when it is over"""
        a = abs(e); T = now - m["t0"]; t_ = m["t"]
        if a <= MAN_END_DEG and t_ not in ("R", "B", "S"): return None
        if now - m["tb"] > (14.0 if kd != "half" else 20.0): self.c.ctx.inc("vdrive_man_timeout"); return None
        sg = 1.0 if e > 0 else -1.0
        if t_ != "B" and sg != m["sg"] and a < 150.0: m["sg"] = sg
        mk = m.get("mk")   # no way on and no turn for MAN_STILL_S: the metal is against something the map does not show -> the other way
        if mk is None or now - mk[0] > 3.0: m["mk"] = (now, x, z, h)
        elif now - mk[0] >= MAN_STILL_S:
            d_, a_ = math.hypot(x - mk[1], z - mk[2]), abs(wrap(math.degrees(h - mk[3]))); still = d_ < 0.5 and a_ < 5.0; m["mk"] = (now, x, z, h)
            if still and T > 2.0 and _slow500.goes(now - mk[0], d_, a_): still = False; self.c.ctx.inc("vdrive_man_slow")   # s8t500 SLOWMOVE: it moves, only slowly
            if still:
                self.c.ctx.inc("vdrive_man_still"); m["n"] += 1
                if t_ == "F": m.update(t="R", t0=now, x0=x, z0=z); return m
                if t_ == "R": m.update(t="F", t0=now, x0=x, z0=z); return m
                if t_ == "A": m.update(t="P", t0=now, g=-1.0, e0=a); return m
                if t_ == "P" and m["n"] % 2 == 0:   # the hull cannot swing either way: 4 m along the freer way, then again
                    sf = self.arc(x, z, h, 0.0, 6.0, 1, obs, 2.0, front)[0]; sr = self.arc(x, z, h, 0.0, 6.0, -1, obs, 2.0, rear)[0]
                    m.update(t="S", t0=now, x0=x, z0=z, g=1.0 if sf >= sr else -1.0, dist=4.0); return m
                if t_ == "P": m.update(t0=now, e0=a, g=-m["g"]); return m
                if t_ == "S" and m["n"] < 4: m.update(t0=now, x0=x, z0=z, g=-m["g"]); return m
                return None
        if t_ == "A":
            fr = self.arc(x, z, h, m["sg"] / m["R"], max(3.0, m["R"] * math.radians(a - 20.0)), 1, obs, 3.0, front)
            if fr[4] is not None and fr[0] < 2.5: return self.begin(d, kd, P, x, z, h, e, obs, spd, front, rear, now) if T > 0.3 else m
        elif t_ == "F":
            mk_ = MAN_K.get(kd, 0.15) * min(1.15, P["g"]); sf = self.arc(x, z, h, m["sg"] * mk_, 5.0, 1, obs, 3.0, front)[0]
            if sf < 1.3 and T > 0.4 and m["n"] < 8:
                sr = self.arc(x, z, h, m["sg"] * mk_ * 0.9, 8.0, -1, obs, 2.0, rear)[0]
                if sr > 1.5: m.update(t="R", t0=now, x0=x, z0=z, n=m["n"] + 1)
            elif MANCIRCLE_ON and T > 0.4 and m["n"] < 8 and self.in_circle(d, x, z, h, m["sg"], 1.0 / mk_):   # s8t476 MANCIRCLE: it would orbit the point - back and swing
                sr = self.arc(x, z, h, m["sg"] * mk_ * 0.9, 8.0, -1, obs, 2.0, rear)[0]
                if sr > 1.5: m.update(t="R", t0=now, x0=x, z0=z, n=m["n"] + 1); self.c.ctx.inc("vdrive_mancircle")
        elif t_ == "R":
            mk_ = MAN_K.get(kd, 0.15) * min(1.15, P["g"]); sr = self.arc(x, z, h, m["sg"] * mk_ * 0.9, 3.0, -1, obs, 2.0, rear)[0]; bk = math.hypot(x - m["x0"], z - m["z0"])
            need = min(10.0, math.radians(max(0.0, a - 20.0)) / mk_)
            sf = self.arc(x, z, h, m["sg"] * mk_, max(3.0, need), 1, obs, 3.0, front)[0]
            if T > 0.6 and (a < 40.0 or sr < 1.2 or bk > 7.5 or (bk > 2.0 and sf >= need)):
                if a <= MAN_END_DEG: return None
                m.update(t="F", t0=now, x0=x, z0=z, n=m["n"] + 1)
        elif t_ == "P":
            if T > 1.6:
                if m["e0"] - a < 10.0 and not (m.get("slow", 0) < 3 and _slow500.goes(T, 0.0, m["e0"] - a)): m["g"] = -m["g"]; m["n"] += 1; m["slow"] = 0; self.c.ctx.inc("vdrive_pivot_gear")
                elif m["e0"] - a < 10.0: m["slow"] = m.get("slow", 0) + 1; self.c.ctx.inc("vdrive_man_slow")   # s8t500 SLOWMOVE: three looks in this gear
                m["t0"] = now; m["e0"] = a
        elif t_ == "S":
            if a <= MAN_END_DEG and m["g"] > 0: return None
            if math.hypot(x - m["x0"], z - m["z0"]) >= m["dist"] or T > 6.0: d.pop("man", None); return self.begin(d, kd, P, x, z, h, e, obs, spd, front, rear, now) if a > MAN_END_DEG else None
        elif t_ == "B":
            sr = self.arc(x, z, h, 0.0, 3.0, -1, obs, 2.0, rear)[0]; bk = math.hypot(x - m["x0"], z - m["z0"])
            if T > 0.5 and (bk > m.get("dist", 5.0) or sr < 0.8 or T > 4.0): return None
        return m

    # ---- each tick ----
    def drive(self, i, b, v, st, x, z, hull, role, now):
        """-> (steer, throttle) along st['path'] (crew.follow)"""
        c = self.c; pth = st.get("path"); d = st.setdefault("vd", {}); kd, P, hw, front, rear, _g = self.kind(v); self.map_(self.clear_hw(d, pth, kd, hw, x, z, now))
        tr = d.setdefault("tr", []); tr.append((now, x, z)); del tr[:-8]
        spd = st.get("spd", 0.0); vs = spd; dt_ = now - tr[0][0]
        if dt_ > 0.03:
            fs, fc = math.sin(math.radians(hull)), math.cos(math.radians(hull))
            vs = ((x - tr[0][1]) * fs + (z - tr[0][2]) * fc) / dt_
        d["vs"] = vs
        if not self.advance(st, d, pth, x, z, hull, abs(vs), now): return 0.0, 0.0
        if self.loop(i, v, st, d, pth, x, z, hull, role, now): return 0.0, 0.0
        dend = math.hypot(pth[-1][0] - x, pth[-1][1] - z)
        if now - d.get("tp", -1e9) >= PLAN_S:
            d["tp"] = now; self.plan(i, v, st, d, pth, x, z, hull, role, max(0.0, vs), now)
        e = d.get("e", 0.0); st["why"] = "follow"
        if abs(e) > 120.0 and dend < 30.0 and role in ("tank", "td") and st.get("face_hd") is not None and abs(wrap(st["face_hd"] - hull)) < 90.0 and c.clear_dir(x, z, hull, -1.0):
            er = wrap(e + 180.0); st["why"] = "rev_short"; c.ctx.inc("crew_rev_short"); d.pop("man", None)   # v54: a short move to a point behind while the front faces the threat -> back into it
            return max(-1.0, min(1.0, er / 25.0)) * c._sign(v, -1), -1.0
        yr = st.get("hrate", 0.0); m = d.get("man"); d["man_t"] = m["t"] if m else None
        cs = st.get("cmd_steer", 0.0) * c._sign(v, 1) if st.get("cmd_thr", 0.0) >= 0.0 else 0.0   # the steer the hull has been getting, + = heading up
        if abs(cs - d.get("cs", 0.0)) > 0.25 or (cs > 0) != (d.get("cs", 0.0) > 0): d["cs"] = cs; d["cs_t"] = now
        d["cs_h"] = cs; self.learn(v, d, kd, P, vs, yr, now)
        if m is not None:
            t_ = m["t"]; st["why"] = "man " + t_; d["pl"] = 0.0
            if t_ == "F":
                if vs < -0.8: return 0.0, 1.0
                return m["sg"] * (0.5 if kd == "half" and abs(vs) < 1.2 else 1.0) * c._sign(v, 1), (1.0 if vs < (CAR_V_MAN if kd == "car" else 3.0) else 0.0)
            if t_ == "R":
                if vs > 0.8: return 0.0, -1.0
                return m["sg"] * (0.5 if kd == "half" and abs(vs) < 1.0 else 1.0) * c._sign(v, -1), (-1.0 if vs > -4.0 else 0.0)
            if t_ == "B":
                if vs > 0.8: return 0.0, -1.0
                k_ = m.get("k", 0.0)
                return (math.copysign(1.0 if kd == "track" else 0.8, k_) * c._sign(v, -1) if k_ else 0.0), (-1.0 if vs > -3.5 else 0.0)
            if t_ == "S":
                if vs * m["g"] < -0.8: return 0.0, m["g"]
                return 0.0, (m["g"] if vs * m["g"] < 3.0 else 0.0)
            if t_ == "P":
                lead = e - yr * 0.35
                if lead * e <= 0.0: return 0.0, 0.0   # the hull's own swing brings it round
                return m["sg"] * c._sign(v, 1 if m["g"] > 0 else -1), m["g"]
            r = math.degrees(max(2.0, vs) / m["R"]) * m["sg"]   # 'A': the turn as an arc
            return self.steer_for(kd, P, r, yr, vs, 1.0 / m["R"] * m["sg"], True) * c._sign(v, 1), (1.0 if vs < ARC_V_TRK else 0.0)
        kap = d.get("kap", 0.0); vt = d.get("vt", 3.0); k_ = c.vn.k(x, z) if c.vn.slip is not None else None; nw = k_ is not None and bool(c.vn.slip_near[k_])   # beside a slope into water: no pulses (crew.edge_guard reads a pulse as a held turn)
        if nw: d["pl"] = 0.0
        steer = self.steer_for(kd, P, math.degrees(kap * max(2.0, vs)), yr, vs, kap, abs(e) > 45.0, None if nw else d) * c._sign(v, 1)
        if vs < -0.8: return steer, 1.0
        if SMOOTH_ON:   # s8t427: a dead band; the brake holds until the speed is there
            lo_, hi_ = HOLD_BAND[kd]; th0 = d.get("thr", 1.0)
            if vt < 3.0: lo_ = hi_ = 0.0
            thr = -1.0 if vs > vt + (0.3 if th0 < 0.0 else 0.5 if d.get("what") is not None or d.get("lim") == "lead" else max(1.2, 0.15 * vt)) else 1.0 if vs < (vt + hi_ if th0 > 0.0 else vt - lo_) else 0.0
            if thr < 0.0: c.ctx.inc("vdrive_brake")
            elif thr == 0.0 and th0 > 0.0: c.ctx.inc("vdrive_cut")
            d["thr"] = thr
            if thr < 0.0:
                q_ = min(1.0, (3.0 + 2.0 * (vs - vt)) / BRAKE_FULL)
                if d.get("what") is None and d.get("lim") != "lead" and not d.get("gw"): q_ = min(q_, BRAKE_OPEN)
                if th0 >= 0.0: d["bp"] = 1.0 - q_   # (the first tick brakes)
                d["bp"] = d.get("bp", 0.0) + q_
                if d["bp"] >= 1.0: d["bp"] -= 1.0
                else: thr = 0.0
        else:
            thr = 1.0 if vs < vt else 0.0
            if vs > vt + max(1.5, 0.25 * vt): thr = -1.0; c.ctx.inc("vdrive_brake")
        if d.get("what") == "veh" and vt < 0.6 and vs < 1.2:
            c.ctx.inc("vdrive_veh_hold")
            if self.jam(i, v, st, d, x, z, hull, now): return 0.0, -1.0
        if d.get("gw") and vs < 1.0 and getattr(c, "gvw", None) is not None: c.gvw.mouth(i, v, st, d, x, z, hull, now)   # s8t429 PULLOFF
        if thr == 0.0: c.ctx.inc("vdrive_coast")
        c.ctx.inc("vdrive_ticks"); c.ctx.inc("vdrive_v10", int(10 * max(0.0, min(30.0, vs)))); c.ctx.inc("vdrive_vt10", int(10 * min(20.0, vt)))
        return steer, thr

    def steer_for(self, kd, P, r, yr, vs, kap, hard, d=None):
        """|steer| <= 1 that gives turn rate r (deg/s) at speed vs, fed back with the measured rate yr"""
        if kd == "car":
            kf = 0.2 * P["g"] / (1.0 + (max(0.0, vs) / 6.0) ** 2); s = math.copysign(min(1.0, abs(kap) / kf) ** (1.0 / CAR_EX), kap); fb = max(-0.3, min(0.3, 0.012 * (r - yr))) if vs > 2.0 else 0.0
            return max(-1.0, min(1.0, s + fb))
        a = abs(r)
        if d is not None and not hard and PULSE:   # s8t311 STEER IN PULSES (FACTS [V DRVPROBE 21:44 round, probe311.py]: a half-track with 0.1-0.35 steer gains 0.2-0.4 m/s2, 1.4-1.8 without; it turns
            # 9 deg/s then, 25-31 at full lock for hardly more speed (6 deg per m/s lost against 14); tanks 13-15 deg/s for 0.6-0.9 m/s2; small steer was on 25-35 % of the driving): nothing
            # below R_ON, then a decided turn until it points right (the hull's own swing ends it)
            q = PULSE[kd]; on = d.get("pl", 0.0)
            if on and (r * on <= 0.0 or a < q[1] or (yr * on > 0.0 and abs(yr) > q[3] * a)): on = 0.0
            elif not on and a > (PULSE_OPEN if SMOOTH_ON and d.get("open") else q[0]) and not (yr * r > 0.0 and abs(yr) > a): on = 1.0 if r > 0 else -1.0   # (not while the hull still swings faster than wanted)
            d["pl"] = on
            if on:
                # v59z219: the speed-scaled law (cap 0.85) of the s8t311 review is out again - drive310, 40 Anzio routes: StuG 47 stuck / 39 of 40 routes with it, 4 / 40 without
                return on * max(q[2], min(0.6 if kd == "track" else 1.0, (a / P["yf"]) ** (1.0 / P["ex"])))
            if not d.get("dodge"): return 0.0
        elif d is not None and hard: d["pl"] = 0.0
        if a < 2.0 and abs(yr) < 4.0: return 0.0
        ff = min(1.0, (a / P["yf"]) ** (1.0 / P["ex"])) * (1.0 if r > 0 else -1.0)
        s = ff + max(-0.35, min(0.35, 0.012 * (r - yr)))
        lim = 1.0 if hard and vs < 5.0 else 0.6
        return max(-lim, min(lim, s))

    def bump(self, v, st, x, z, hull, sg, now):
        """stuck though the map is open: what the hull pushed against (in front of its leading end) is an object for BUMP_S - the next arcs go round it"""
        if (st.get("vd") or {}).get("lw", 99.0) < 8.0: return   # (in a lane it is the side wall: an object in the middle would shut the lane)
        kd, P, hw, front, rear, _g = self.kind(v); h = math.radians(hull); e = (front if sg > 0 else rear) + 0.6
        ob = st.setdefault("vd", {}).setdefault("objs", []); ob.append([x + math.sin(h) * e * sg, z + math.cos(h) * e * sg, now + BUMP_S, 1]); del ob[:-24]; self.c.ctx.inc("vdrive_bump")
    def feel(self, i, v, st, x, z, hull, now):
        """v59z181's feeler rays, used as obstacles instead of a steer override: three rays every 0.2 s from just in front of the hull at 1 m height; an object
        hit (terrain and soldier bodies ignored) is remembered OBJ_KEEP_S and the arcs go round it"""
        from .core import BODY_VT
        c = self.c
        if not hasattr(c.ctx, "ray_submit"): return
        d = st.setdefault("vd", {}); f = d.setdefault("feel", {}); gm = f.get("gm")
        if gm is not None and now - f["t"] > 0.02:
            rr = c.ctx.ray_take(gm); f["gm"] = None; ob = d.get("objs")
            if ob:   # a ray that goes on through an object's spot: it is not there
                for k, q in rr.items():
                    if q is None: continue
                    sx, sz, ux, uz = f["src"][k]; dd = float(q[1]) if q[0] != 0 else f["L"]
                    ob[:] = [w for w in ob if len(w) > 3 or not (0.5 < (w[0] - sx) * ux + (w[1] - sz) * uz < dd - 1.2 and abs((w[0] - sx) * uz - (w[1] - sz) * ux) < 0.35)]
            for k, q in rr.items():
                if q is not None and q[0] != 0 and (len(q) < 3 or q[2] not in ("0x00000000", BODY_VT)):
                    sx, sz, ux, uz = f["src"][k]; dd = float(q[1])
                    if dd > f["L"] - 0.05: continue
                    ox, oz = sx + ux * dd, sz + uz * dd; ob = d.setdefault("objs", [])
                    # a ray along the level hits the rising deck of a bridge or a ramp: no objects on decks and in lanes; elsewhere the same spot has to be hit from two places 1 m apart
                    if d.get("lw", 99.0) < 10.0 or (v.get("y") or 0.0) - c.vn.height(x, z) > 1.5 or (c.vn.bank is not None and c.vn.wetf is not None and c.vn.wetf(ox, oz)): continue
                    cd = d.setdefault("cand", []); cd[:] = [q for q in cd if now - q[4] < 4.0]; ok_ = False
                    for q in cd:
                        if math.hypot(q[0] - ox, q[1] - oz) < 0.8:
                            if math.hypot(q[2] - x, q[3] - z) >= 1.0: ok_ = True
                            break
                    else: cd.append((ox, oz, x, z, now)); del cd[:-30]
                    if not ok_ and not any(math.hypot(w[0] - ox, w[1] - oz) < 1.0 for w in ob): continue
                    if any((WRECKWALL_ON or c.veh.alive(o)) and r_ != v["root"] and math.hypot(o["x"] - ox, o["z"] - oz) < 4.5 for r_, o in c.veh.v.items()): continue   # a vehicle: obstacles() has it (s8t472: wrecks too)
                    for w in ob:
                        if math.hypot(w[0] - ox, w[1] - oz) < 1.0: w[2] = now + OBJ_KEEP_S; break
                    else:
                        ob.append([ox, oz, now + OBJ_KEEP_S]); del ob[:-24]; c.ctx.inc("vdrive_obj")
                        if c.ctx.stats["vdrive_obj"] <= 40: c.ctx.log(f"FEEL bot{i} {v.get('name')} at ({x:.0f},{z:.0f}) hd {hull:.0f} spd {st.get('spd', 0.0):.1f}: object at ({ox:.1f},{oz:.1f}), {dd:.1f} m from the hull - the arcs go round it")
        if f.get("gm") is None and now - f.get("t", -1e9) >= 0.2:
            h = math.radians(hull); kd, P, hw, front, rear, _g = self.kind(v); o_ = front + 0.4; sx, sz = x + math.sin(h) * o_, z + math.cos(h) * o_; y0 = (v.get("y") or 0.0) + 1.0
            L = max(6.0, min(18.0, max(0.0, d.get("vs", 0.0)) * 1.5)); src = {}; rq = {}
            for k, a in (("c", 0.0), ("l", -24.0), ("r", 24.0)):
                ux, uz = math.sin(h + math.radians(a)), math.cos(h + math.radians(a)); src[k] = (sx, sz, ux, uz); rq[k] = (i, (sx, y0, sz), (ux * L, 0.0, uz * L))
            f["src"] = src; f["L"] = L; f["gm"] = c.ctx.ray_submit(rq); f["t"] = now
