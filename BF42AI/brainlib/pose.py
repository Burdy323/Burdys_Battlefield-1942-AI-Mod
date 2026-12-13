"""v37d target pose (user 01:29: an enemy crawled up beside brain bots that stared at it and did not shoot).
FACTS: the DLL fire gate aims at the target's real body by pose (bf42ai.c v77 tgtOff: stand +0.30, crouch -0.23, lying -0.75 over the
position point), but Python's rays (vision, fight line of sight, spot searches) aimed every target at position + CHEST (0.30) -> a prone
enemy looked 'visible' 1.05 m above its body while the DLL's line of fire to the body was blocked (r49 lying: los 379 / go 1350).
Pose = 0x4F6CA0(body) (disassembled 2026-10-28): flags = 0x613440(body+0x2C0): idx = [body+0x2E0] (signed, < 0 -> 0),
table = [[0x9C9664]+0x18] (count ([..+0x1C]-[..+0x18])/4), state = table[idx], flags = [state+0x2C]; flags & 0x20 -> crouch (1),
else flags & 0x40 -> lying (2), else standing (0). Read here with async peeks, every bot about every 0.3 s."""
import struct, time
OFF = {0: 0.30, 1: -0.23, 2: -0.75}   # DLL v77 tgtOff (offsets below the camera are DESIGN there)
CHEST = 0.30
BUDGET = 10
# v59z131 (USER 2026-11-18: 'MGs are accurate now when standing ... However, when their target is prone, they tend to miss low ... when I'm sniping
# on the mountain edge near the end'). FACTS [V replay 20261118-002139]: rounds passing within 1.5 m of the player late in the round, height at
# his position minus his position point: stationary MG42 at 184 m -1.42 m (t 555), PanzerIV MG42 at 187 m -1.9..-2.2 (t 477), -0.55..-0.76 (t 460);
# his own No4Sniper rounds lying left 0.70 m below his position point (t 506-526) - a prone man's body is about 0.75 m under the point
# (DLL tgtOff lying -0.75), the standing point is ~0.97 m over the ground. The gunners aimed at point + GUN_AIM_DY (0) + (tgtOff - CHEST)
# = -1.05 for a prone man (the v59z129 standing correction -0.3 applied to every pose) = at the ground under him. NOW [D from those V
# heights]: the aim over the position point by pose - standing 0 (v59z129, confirmed by the user), crouched -0.35 (body 0-1.2 m: middle
# ~0.6 m over the ground), prone -0.75 (the body's own height)
GUN_POSE_DY = {0: 0.0, 1: -0.35, 2: -0.75}

class Poses:
    def __init__(self, ctx, items, human):
        self.ctx, self.items, self.human = ctx, items, human
        self.pose = {}; self.base = None; self.cnt = 0; self._rr = 0; self._asked = 0.0
        ctx.on("peek o", self._on)
    def dy(self, e):
        """height correction for rays aimed at e's chest (position + CHEST): DLL aim offset of its pose minus CHEST (0 if unknown)."""
        p = self.pose.get(e); return 0.0 if p is None or time.time() - p[1] > 1.5 else OFF[p[0]] - CHEST
    def gun_dy(self, e):
        """v59z131 aim height for MGs / tank guns over e's position point by its pose (GUN_POSE_DY; standing 0 = gunner.GUN_AIM_DY)"""
        p = self.pose.get(e); return 0.0 if p is None or time.time() - p[1] > 1.5 else GUN_POSE_DY.get(p[0], 0.0)
    def _body(self, e):
        if e == "H": return getattr(self.human, "body", None)
        inv = self.items.inv.get(e); return inv and inv.get("body")
    def tick(self, now):
        if self.base is None:
            if now - self._asked > 1.0: self._asked = now; self.ctx.send("peek oT.0 0x9c9664 4")
            return
        tn = time.time(); keys = []
        for e, b in self.ctx.bots.items():   # v59z26 (offline sim: ~880 peeks/s here): B field 20 = DLL bodyPose = the same 0x4F6CA0 (bf42ai.c:270) [V]
            if b["kind"] != 2: continue
            if b.get("pose") in (0, 1, 2): self.pose[e] = (b["pose"], tn); self.ctx.inc("pose_from_b")
            else: keys.append(e)
        if getattr(self.human, "pos", None): keys.append("H")
        if not keys: return
        for k in range(min(BUDGET, len(keys))):
            e = keys[(self._rr + k) % len(keys)]; bo = self._body(e)
            if bo: self.ctx.send(f"peek oI.{e}.{bo:x} {bo + 0x2E0:#x} 4")
        self._rr += BUDGET
    def _on(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        tag = p[1][1:].split("."); v = struct.unpack("<I", bytes.fromhex(p[3])[:4])[0]
        if tag[0] == "T":
            if tag[1] == "0": self.ctx.send(f"peek oT.1 {v + 0x18:#x} 8")
            else:
                b0, b1 = struct.unpack("<II", bytes.fromhex(p[3])[:8]); self.base = b0; self.cnt = (b1 - b0) // 4 if b1 > b0 else 0
                self.ctx.log(f"POSE table {b0:#x} count {self.cnt}")
        elif tag[0] == "I":
            e = "H" if tag[1] == "H" else int(tag[1]); idx = struct.unpack("<i", struct.pack("<I", v))[0]
            if idx < 0 or idx >= self.cnt: self.pose[e] = (0, time.time()); return
            self.ctx.send(f"peek oS.{tag[1]} {self.base + idx * 4:#x} 4")
        elif tag[0] == "S":
            if v: self.ctx.send(f"peek oF.{tag[1]} {v + 0x2C:#x} 4")
        elif tag[0] == "F":
            e = "H" if tag[1] == "H" else int(tag[1]); f = v & 0xFF
            ps = 1 if f & 0x20 else (2 if f & 0x40 else 0); self.pose[e] = (ps, time.time()); self.ctx.inc(f"pose_seen_{ps}")
