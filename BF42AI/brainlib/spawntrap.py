"""s8t490 SPAWNTRAP - a spawn point under fire is not used again and again
FACT [V soak rounds 12-21 02:49 FH Goodwood, 03:03 FH Battle of Foy]: Foy, minutes 5-8: 145 Allied dead, 124 of them within 45 m of their forward spawn point (bridgebunker, spawn group 5), half of them less than
47 s after they chose it (waiting for the spawn included): an 88, a mortar and an MG stood 70-110 m from it. Every dead man chose the same group again - the walk from it was the shortest (130 m against 594 m from the
base) and nothing counted what became of the men who came out there; the Sherman at the base stood empty all that time, because a vehicle costs more than a 130 m walk.
RULE [D]: a man who dies within TRAP_LIFE_S of his spawn and TRAP_R of the place counts against that spawn group; from TRAP_MIN of them in TRAP_S on the group costs TRAP_M more metres for each (TRAP_MAX_M at most),
at least TRAP_KEEP_S long, for every goal farther than TRAP_CP_M from it. So the men take another own group, or a vehicle / plane that waits; with no other choice nothing changes - nobody is ever held back."""
import math
from . import switches as _sw490
ON = _sw490.flag("spawntrap", True)
TRAP_LIFE_S, TRAP_R, TRAP_S, TRAP_MIN, TRAP_M, TRAP_MAX_M, TRAP_KEEP_S, TRAP_CP_M, TRAP_GRP_M = 35.0, 60.0, 60.0, 5, 40.0, 600.0, 75.0, 80.0, 45.0


class SpawnTrap:
    def __init__(self, ctx): self.ctx = ctx; self.born = {}; self.alive = {}; self.q = {}; self.on = {}; self.n = {}
    def _group(self, groups, t, x, z):
        best = None
        for g, v in groups.items():
            if v["team"] != t: continue
            for px, _, pz in v["pts"]:
                d = math.hypot(px - x, pz - z)
                if d < TRAP_GRP_M and (best is None or d < best[0]): best = (d, g)
        return best[1] if best else None
    def row(self, i, t, b, dead, groups, now):
        """every pass of spawnsel.tick: one man's row (dead or gone = dead)"""
        if not ON or t not in (1, 2): return
        a = self.alive.get(i); self.alive[i] = not dead
        if not dead:
            if a is False and b.get("x") is not None:
                g = self._group(groups, t, b["x"], b["z"]); self.born[i] = (now, b["x"], b["z"], t, g)
                if g is not None: self.n[(t, g)] = self.n.get((t, g), 0) + 1
            return
        o = self.born.pop(i, None)
        if o is None or a is False or o[4] is None or b.get("x") is None: return
        if now - o[0] > TRAP_LIFE_S or math.hypot(b["x"] - o[1], b["z"] - o[2]) > TRAP_R or o[3] != t: return
        k = (t, o[4]); q = self.q.setdefault(k, []); q.append(now); q[:] = [s for s in q if now - s < TRAP_S]; self.ctx.inc("spawntrap_dead")
        if len(q) >= TRAP_MIN:
            m = min(TRAP_MAX_M, TRAP_M * len(q)); u = self.on.get(k)
            if u is None or now > u[1]:
                self.ctx.inc("spawntrap_on"); self.ctx.log(f"SPAWNTRAP t{t} group {o[4]} at ({o[1]:.0f},{o[2]:.0f}): {len(q)} men dead within {TRAP_LIFE_S:.0f} s of their spawn in {TRAP_S:.0f} s - costs {m:.0f} m more")
            self.on[k] = (max(m, u[0]) if u is not None and now <= u[1] else m, now + TRAP_KEEP_S)
    def cost(self, t, g, px, pz, cp, now):
        """metres spawn group g of team t costs more for a man with the goal cp = (x, z)"""
        if not ON: return 0.0
        u = self.on.get((t, g))
        if u is None or now > u[1] or (cp is not None and math.hypot(px - cp[0], pz - cp[1]) < TRAP_CP_M): return 0.0
        self.ctx.inc("spawntrap_cost"); return u[0]
