"""v22: what kind of object a bot's threat is (soldier or not), resolved from the threat handle in the B row (field 10).
Facts (bf42ai.c resolveHandle / onCond, ARCHITECTURE.md, BF42AI.log):
  handle: low 16 bits = index, high 16 = generation; table base = [[0xA786F0]]; entry = base + index*8 - 8 (object at +0, gen word at +6).
  The resolved object has vtable 0x93A2D0 (2112/2112 targets in BF42AI.log) and its +0x20 is the world object (realOf).
  Soldier world objects have vtable 0x936BA0 ('SOLDIER object vtable' in BF42AI.log).
  -> kind 'soldier' if [[obj+0x20]] == 0x936BA0, 'other' (vehicle/emplacement - UNVERIFIED which) for any other readable vtable,
     None while resolving or unreadable. Cached per handle (handles carry a generation, so a reused index gets a new handle)."""
import struct

SOLDIER_VT = 0x936BA0
HANDLE_TABLE = 0xA786F0

class Targets:
    def __init__(self, ctx):
        self.ctx, self.kind, self.vt = ctx, {}, {}
        ctx.on("peek h", self._peek)
    def of(self, h):
        """h = threat handle (hex str from the B row). -> 'soldier' / 'other' / None (unknown yet)."""
        if not h or int(h, 16) == 0: return None
        if h not in self.kind:
            self.kind[h] = None; self.ctx.send(f"peek h{h}.0 {HANDLE_TABLE:#x} 4")
        return self.kind[h]
    def _peek(self, data):
        p = data.split()                       # 'peek h<handle>.<step> <addr> <hex>' or '... ERR'
        if len(p) < 4: return
        h, step = p[1][1:].split("."); step = int(step)
        if p[3] == "ERR": self.kind[h] = "?"; self.ctx.inc("tgtErr"); return
        v = struct.unpack_from("<I", bytes.fromhex(p[3]), 0)[0]; hv = int(h, 16)
        if step == 0: self.ctx.send(f"peek h{h}.1 {v:#x} 4")                                   # tb -> base
        elif step == 1: self.ctx.send(f"peek h{h}.2 {v + (hv & 0xFFFF) * 8 - 8:#x} 8")       # entry
        elif step == 2:
            gen = struct.unpack_from("<H", bytes.fromhex(p[3]), 6)[0]
            if gen != hv >> 16 or not v: self.kind[h] = "?"; self.ctx.inc("tgtStale"); return
            self.ctx.send(f"peek h{h}.3 {v + 0x20:#x} 4")                                       # obj -> world object
        elif step == 3:
            if not v: self.kind[h] = "?"; return
            self.ctx.send(f"peek h{h}.4 {v:#x} 4")
        elif step == 4:
            self.vt[h] = v; self.kind[h] = "soldier" if v == SOLDIER_VT else "other"
            self.ctx.inc(f"tgt_{self.kind[h]}")
            if self.kind[h] == "other" and self.ctx.stats.get("tgt_other", 0) <= 10:
                self.ctx.log(f"target {h}: world object vtable {v:#x} (not a soldier)")
