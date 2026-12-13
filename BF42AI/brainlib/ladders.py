"""v59r LAND LADDERS (USER 2026-11-05: 'make sure all of this logic is applied to prior maps we've ran (Tobruk, Cassino, Stalingrad) - i.e.
ladder usage'). Ships keep their own ladder code (naval.py); this module is for every other ladder of a map.
FACTS: [V s8t22 level archives, tools/laddergen.py] Stalingrad 12 ladders (6 ladder_10m_m1 + 6 in repport_tan1_m1), Tobruk 11 (bunker2_m1,
factory_m1, guardtow_m1), Cassino 2 (ladder_10m_m1) -> Maps/<key>/ladders.json (mapbuild FAST step, every map). No stationary gun of these
maps is within 10 m of a ladder [V guns.json] - no land goal needs a ladder yet; what matters is a bot that latched onto one (the game attaches
a soldier walking into a ladder; W climbs). CLIMB METHOD [V s8t21 CAL, the user on ladders + ropes: W only, up AND down - the view decides;
bots on ships: look down ~3 s then W descended 5 of 6]: down = look down LADDER_PITCH_S (lookY +1 = 30 deg/s, REFERENCE 3.2) then W + look down;
up = W + look up.
DESIGN [D]: a bot HANGING on a land ladder (within HANG_XZ of its centre, floor between bottom + 0.6 and top - 0.8, more than HANG_AGL above the
terrain, two ticks running) climbs DOWN to the ground (land goals are on the ground) unless its current goal is above the ladder top - then UP.
Done at bottom + 0.6 (down) / top - 0.8 (up, then steps forward); 12 s without -> jump off; a ladder is ignored by that bot for COOL_S after."""
import os, json, math

HANG_XZ, HANG_AGL = 1.0, 1.6
LADDER_PITCH_S = 3.0
FAIL_S, COOL_S = 12.0, 5.0
FOOT_UP = 1.0   # position point ~1.0 m above the floor [V nav3d FOOT_UP]
# v59z190 (USER Mimoyecques 2026-11-25 09:21 test, pic: a bot on the guardtow_m1 platform near axis_airport 'seemed unable to go down a ladder').
# FACTS [V bf42brain.log + replay 20261125-092152]: 5 of 6 climbs of that ladder (915.0,555.05, 55.3..66.3) ended 'FAILED: floor 56.3 -> 65.0
# after 12 s - jump off' - the platform floor is 65.0 (soldiers stand on it at y 66.0 for 11-401 s, bot23 manned the MG there 379 s), the done
# test wanted top - 0.8 = 65.47, so every climber hung at the top 12 s and jumped; a man on the platform at the gun counted as 'hanging' within
# 1 m of the centre; nothing walked a man on the platform back onto the ladder ('NAV3D bot23 ... no plan at node 91' after leaving the gun) [D]:
UP_DONE_M = 1.5                          # an UP climb is done at top - this (the floor of a platform the ladder top rail stands over)
TOP_R, TOP_DY, TOP_IDLE_S, TOP_WALK_S, TOP_COOL_S, TOP_AGL = 5.0, 1.0, 3.0, 8.0, 20.0, 4.0   # a man on foot within TOP_R of the ladder at its top
#   (floor top - UP_DONE_M - 0.5 .. top + TOP_DY, TOP_AGL over the terrain) whose goal is below, for TOP_IDLE_S -> walks onto it looking down;
#   no latch within TOP_WALK_S -> that ladder is left alone TOP_COOL_S


def _wrap(a): return (a + 180.0) % 360.0 - 180.0


class LandLadders:
    def __init__(self, ctx, mapdir):
        self.ctx = ctx; self.L = []; self.st = {}; self.cool = {}; self.seen = {}
        p = os.path.join(mapdir, "ladders.json") if mapdir else None
        try:
            self.L = json.load(open(p)).get("ladders") or []
            ctx.log(f"LADDERS land: {len(self.L)} from {p}")
        except (OSError, ValueError, TypeError) as e:
            ctx.log(f"LADDERS land: none ({e!r})")

    def _hanging(self, b):
        x, y, z = b.get("x"), b.get("y"), b.get("z")
        if x is None or y is None: return None
        fl = y - FOOT_UP; terr = b.get("terr")
        if terr is not None and y - terr < HANG_AGL: return None
        for k, L in enumerate(self.L):
            c = L["centre"]
            if math.hypot(x - c[0], z - c[2]) < HANG_XZ and L["bottom_y"] + 0.6 < fl < L["top_y"] - UP_DONE_M: return k   # v59z190: was top - 0.8 (the platform floor)
        return None

    def _on_top(self, b):
        """v59z190 -> ladder index when bot b stands on foot at a ladder's top (see TOP_R), else None"""
        x, y, z = b.get("x"), b.get("y"), b.get("z")
        if x is None or y is None or b.get("seated") == 1 or b.get("bseat") == 1 or b.get("gun") is not None or b.get("veh") not in (None, "0x00000000", "0"): return None
        fl = y - FOOT_UP; terr = b.get("terr")
        if terr is not None and y - terr < TOP_AGL: return None
        for k, L in enumerate(self.L):
            c = L["centre"]
            if math.hypot(x - c[0], z - c[2]) < TOP_R and L["top_y"] - UP_DONE_M - 0.5 <= fl <= L["top_y"] + TOP_DY: return k
        return None

    def top_step(self, i, b, now, goal_y):
        """v59z190: a man standing on a ladder's top whose goal is below walks onto the ladder (W, facing its centre, looking down) -> True while driven"""
        tw = self.__dict__.setdefault("tw", {}); ts = self.__dict__.setdefault("ts", {})
        k = self._on_top(b)
        if k is None or (goal_y is not None and goal_y > self.L[k]["top_y"] - 3.0) or now < self.cool.get((i, k), 0.0): tw.pop(i, None); ts.pop(i, None); return False
        s0 = ts.get(i)
        if s0 is None or s0[0] != k: ts[i] = (k, now); return False
        if now - s0[1] < TOP_IDLE_S: return False
        L = self.L[k]; c = L["centre"]; w = tw.get(i)
        if w is None or w[0] != k:
            w = tw[i] = (k, now); self.ctx.inc("lladder_top_walk")
            self.ctx.log(f"LLADDER bot{i} {L['tpl']} #{k} on its top (floor {b['y'] - FOOT_UP:.1f}, {math.hypot(c[0] - b['x'], c[2] - b['z']):.1f} m from it), goal below -> walks onto it")
        if now - w[1] > TOP_WALK_S:
            self.ctx.inc("lladder_top_fail"); self.ctx.log(f"LLADDER bot{i} #{k} top walk: not on the ladder after {TOP_WALK_S:.0f} s - left alone {TOP_COOL_S:.0f} s")
            self.cool[(i, k)] = now + TOP_COOL_S; tw.pop(i, None); ts.pop(i, None); return False
        e = _wrap(math.degrees(math.atan2(c[0] - b["x"], c[2] - b["z"])) - b.get("hd", 0.0))
        self.ctx.send(f"ctl {i} {0.5 if abs(e) < 45.0 else 0} {max(-1.0, min(1.0, e / 90.0)):.3f} 400 0 1.00")
        return True

    def step(self, i, b, now, goal_y=None):
        """-> True when this module drives the bot this tick (the caller skips its other movement)"""
        if not self.L: return False
        st = self.st.get(i)
        if st is None:
            k = self._hanging(b)
            if k is None or now < self.cool.get((i, k), 0.0):
                self.seen.pop(i, None)
                return self.top_step(i, b, now, goal_y) if k is None else False   # v59z190: on the top -> onto the ladder
            (self.__dict__.get("tw") or {}).pop(i, None); (self.__dict__.get("ts") or {}).pop(i, None)
            s0 = self.seen.get(i)
            if not s0 or s0[0] != k: self.seen[i] = (k, now); return False   # two ticks running
            L = self.L[k]; fl = b["y"] - FOOT_UP
            up = goal_y is not None and goal_y > L["top_y"] - 1.5
            st = self.st[i] = dict(k=k, up=up, t0=now, y0=fl); self.seen.pop(i, None); self.ctx.inc("lladder_" + ("up" if up else "down"))
            self.ctx.log(f"LLADDER bot{i} {L['tpl']} #{k} hanging at floor {fl:.1f} (ladder {L['bottom_y']:.1f}..{L['top_y']:.1f}) -> {'UP' if up else 'DOWN'}")
        L = self.L[st["k"]]; c = L["centre"]; fl = b["y"] - FOOT_UP
        if (not st["up"] and fl <= L["bottom_y"] + 0.6) or (st["up"] and fl >= L["top_y"] - UP_DONE_M):   # v59z190: was top - 0.8
            self.ctx.inc("lladder_done"); self.ctx.log(f"LLADDER bot{i} #{st['k']} {'up' if st['up'] else 'down'}: floor {st['y0']:.1f} -> {fl:.1f} in {now - st['t0']:.1f} s")
            if st["up"]: self.ctx.send(f"ctl {i} 1 0 600 0 0")   # step forward off the top
            else: self.ctx.send(f"ctl {i} 0 0 0")
            self.cool[(i, st["k"])] = now + COOL_S; self.st.pop(i, None); return True
        if now - st["t0"] > FAIL_S:
            self.ctx.inc("lladder_fail"); self.ctx.log(f"LLADDER bot{i} #{st['k']} FAILED: floor {st['y0']:.1f} -> {fl:.1f} after {FAIL_S:.0f} s - jump off")
            self.ctx.send(f"jump {i} 200"); self.cool[(i, st["k"])] = now + COOL_S; self.st.pop(i, None); return True
        e = _wrap(math.degrees(math.atan2(c[0] - b["x"], c[2] - b["z"])) - b.get("hd", 0.0))
        if math.hypot(c[0] - b["x"], c[2] - b["z"]) < 0.3: e = 0.0
        look = max(-1.0, min(1.0, e / 90.0))
        if st["up"]: self.ctx.send(f"ctl {i} 1 {look:.3f} 400 0 -1.00")
        else: self.ctx.send(f"ctl {i} {0 if now - st['t0'] < LADDER_PITCH_S else 1} {look:.3f} 400 0 1.00")
        return True

    def drop(self, i): self.st.pop(i, None); self.seen.pop(i, None)
