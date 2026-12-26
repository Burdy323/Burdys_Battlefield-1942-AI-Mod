"""s8t509 PASSPROOF: a drive-through of a learned cell counts when the vehicle got through (USER 'make sure all the self-auditors are functioning correctly')

FACTS [V scratch passwho.py, five rounds BF1918 Amiens, two Broodseinde]: vnav_learned.json holds 'stuck events, drive-throughs' per 4 m cell; stucks >= 3 and >= 3 x the drive-throughs = a wall. A drive-through was counted for every entry into the
cell - the vehicle that shunts to and fro in the trap enters it again and again: 210 of 316 entries into cells with 3+ stucks on Amiens (6 of 20 on Broodseinde) came within 60 s and 12 m of a stuck. The pocket at (1366,838) on Amiens (six vehicles in
ten rounds, one of them 256 s) stood at 7 stucks, 7 drive-throughs: no wall, hardly a cost. Within the round the same count kept VSTUCK_BLOCK_N (3 stucks, no drive-through) from closing it.
RULE [D] (switch passproof): an entry is noted; it counts as a drive-through once the vehicle is OUT_M past the cell within OUT_S and had no stuck since; one vehicle vouches for a cell once in AGAIN_S. Drive-throughs written by the old rule
count half (OLD_DIV; between the two maps' shares)."""
import math
from . import switches as _sw

ON = _sw.flag("passproof", True)
OUT_M, OUT_S, AGAIN_S, KEEP_N = 12.0, 30.0, 60.0, 24
RULE, OLD_DIV = 2, 2


def old_passes(d):
    """what the drive-throughs of the learned file d are divided by"""
    return OLD_DIV if ON and (d.get("prule") or 1) < RULE else 1


def stuck(st, now): st["pp_stuck"] = now


def step(vn, st, x, z, now, inc):
    """each drive tick: the vehicle st of the planner vn is at (x, z)"""
    k = vn.k(x, z); P = st.get("pp")
    if k != st.get("cell_k"):
        st["cell_k"] = k
        if k in vn.prior or k in vn.ev:
            if not ON: vn.note_pass(k); inc("vlearn_pass"); return
            if P is None: P = st["pp"] = []
            if not any(p[0] == k for p in P): P.append((k, x, z, now)); del P[:-KEEP_N]
    if not P: return
    ts = st.get("pp_stuck", -1e9); keep = []; seen = st.setdefault("pp_seen", {})
    for p in P:
        if ts >= p[3]: inc("vlearn_pass_stuck")
        elif math.hypot(x - p[1], z - p[2]) >= OUT_M:
            if now - seen.get(p[0], -1e9) >= AGAIN_S: seen[p[0]] = now; vn.note_pass(p[0]); inc("vlearn_pass")
        elif now - p[3] <= OUT_S: keep.append(p)
        else: inc("vlearn_pass_parked")
    st["pp"] = keep
