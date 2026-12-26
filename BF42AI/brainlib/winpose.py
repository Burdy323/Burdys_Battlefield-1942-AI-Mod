"""s8t510 WINPOSE (switch winpose): a window he can only shoot out of standing is a window for standing men.
FACT [V Broodseinde, server rounds w568 - w570]: fights from a window spot in 'fire crouch / cover crouch' ended 'target out of sight' 417 times, after 5.7 s on average; those in 'fire stand' 241 times, after 16 s. bot43 (w570) at
spot 67901 (1001.3,733.7): saw his enemy, began the fight, crouched 0.8 s later (the pose of the spot), lost him behind the sill, stood up 1.5 s later, saw him again ... 12 minutes, no shot; bot58 (w569) 3 min at (869.6,795.3).
CAUSE: spots.bin (tools, spots.window) knows how far the eyes see up to 60 m; the first pose with 15 m is taken, crouch first. An enemy 150 m off on the slope is not in it.
RULE [D]: BLIND_N fights in a row from the same window that went blind within SHORT_S while crouching -> he fights and watches there standing from now on, and the spot counts as one for standing men toward that bearing for this run.
Counter winpose; log WINPOSE.
WINSHOT (switch winshot). FACT [V w572: 47 fights at windows ended 'rounds blocked short of target (3 impacts 15+ m short) - moving on', bot41 14 times in 63 s from the same one, five men 245 s; w574 bot37 221 s]: the eye sees over what the
rifle does not shoot over. 'Moving on' (v59z45, no fight on that target for 20 s) was undone in the same tick: back to watching from the window, the same enemy, the next fight. RULE [D]: BLOCK_N such ends from one window within BLOCK_S ->
no window toward that bearing for this run, and he goes on with his task. Counter winshot; log WINSHOT."""
BLOCK_N, BLOCK_S = 2, 60.0   # [D]
SHORT_S, BLIND_N = 6.5, 2   # [D]
try:
    from . import switches as _sw; ON = _sw.flag("winpose", True); SHOT_ON = _sw.flag("winshot", True)
except Exception: ON = SHOT_ON = True


def shot(ctx, spots, i, wk, now):
    """the fight from window wk ended because his rounds hit something on the way -> True: he leaves this window"""
    if not SHOT_ON: return False
    q = wk["shots"] = [t for t in wk.get("shots", ()) if now - t < BLOCK_S] + [now]
    if len(q) < BLOCK_N: return False
    ctx.inc("winshot")
    if spots is not None: spots.shut.add((wk["k"], spots.sector(wk["brg"])))
    if ctx.rn("winshot") <= 40: ctx.log(f"WINSHOT bot{i} at window spot {wk['k']}: his rounds hit something on the way in {len(q)} fights - no window toward {wk['brg']:.0f} deg, he goes on")
    return True


def ended(ctx, spots, i, wk, t0, lost, now):
    """the fight from window wk (began at t0) is over, lost = his enemy went out of sight -> True: from now on he stands there"""
    if not ON or wk.get("pose") != "crouch": return False
    if not lost: wk["blind"] = 0; return False
    if now - t0 > SHORT_S: wk["blind"] = 0; return False
    wk["blind"] = wk.get("blind", 0) + 1
    if wk["blind"] < BLIND_N: return False
    wk["pose"] = "stand"; ctx.inc("winpose")
    if spots is not None: spots.up.add((wk["k"], spots.sector(wk["brg"])))
    if ctx.rn("winpose") <= 40: ctx.log(f"WINPOSE bot{i} at window spot {wk['k']}: {BLIND_N} fights went blind crouching - stands there from now on")
    return True
