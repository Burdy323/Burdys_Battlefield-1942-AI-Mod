"""v43a live control-point ownership (user 23:11: bots clumped at a flag and idled ~8 s after the capture; objectives were picked
without knowing who owns a point). EXE FACTS (disasm 2026-10-29): round reset 0x4AF7C7: mgr = [0x97D764]; list = mgr->vt[0x7C]() =
'lea eax,[ecx+0x104]; ret' (cplist, live) -> CP object pointers in [mgr+0x108, mgr+0x10C) (vector begin/end at list+4/+8).
CP object: +0x180 template, +0x190 owner team (0 neutral, 1 axis, 2 allies; setTeam 0x545520 writes it unless template
+0x304 unableToChangeTeam), +0x198 state (init: 1 if neutral else 4), +0xA4 position (cached world matrix row; cplist matched all 5
CPs to ControlPoints.con within 0.1 m). Bot team = player +0xAC (hits.py) - same numbering (team1 = axis)."""
import struct, time

MGR_PTR = 0x97D764
POLL_S, RESOLVE_S = 1.0, 30.0   # DESIGN: owner poll period / re-resolve the CP list (round reset may rebuild it - UNVERIFIED)


class CPs:
    def __init__(self, ctx, nav):
        self.ctx, self.nav = ctx, nav
        self.addr = {}          # name -> CP object address
        self.owner = {}         # name -> team (0/1/2)
        self.state = {}         # name -> state dword
        self.t_res = -1e9; self.t_poll = 0.0; self.ptrs = []
        ctx.on("peek c", self._peek)

    def tick(self, now):
        if now - self.t_res > RESOLVE_S:
            self.t_res = now; self.ctx.send(f"peek c0 {MGR_PTR:#x} 4")
        if self.addr and now - self.t_poll > POLL_S:
            self.t_poll = now
            self.names = sorted(self.addr)
            for k, name in enumerate(self.names):
                self.ctx.send(f"peek c4_{k} {self.addr[name] + 0x190:#x} c")

    def _peek(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": self.ctx.inc("cp_peek_err"); return
        tag, raw = p[1], bytes.fromhex(p[3])
        if tag == "c0":
            mgr = struct.unpack_from("<I", raw, 0)[0]
            if mgr: self.ctx.send(f"peek c1 {mgr + 0x108:#x} 8")
        elif tag == "c1":
            b0, b1 = struct.unpack_from("<II", raw, 0)
            n = (b1 - b0) // 4 if b1 >= b0 else 0
            if 0 < n <= 32: self.ctx.send(f"peek c2 {b0:#x} {4 * n:x}")   # DLL peek length is HEX
        elif tag == "c2":
            self.ptrs = [struct.unpack_from("<I", raw, 4 * k)[0] for k in range(len(raw) // 4)]
            for k, a in enumerate(self.ptrs):
                if a: self.ctx.send(f"peek c3_{k} {a + 0xA4:#x} c")
        elif tag.startswith("c3_"):
            k = int(tag[3:]); x, y, z = struct.unpack_from("<3f", raw, 0)
            if k >= len(self.ptrs) or not self.nav: return
            best = min(((cx - x) ** 2 + (cz - z) ** 2, name) for name, (cx, cz, r) in self.nav.cps.items())
            if best[0] < 9.0:
                if self.addr.get(best[1]) != self.ptrs[k]: self.ctx.log(f"CP {best[1]} at {self.ptrs[k]:#x} ({x:.1f},{z:.1f})")
                self.addr[best[1]] = self.ptrs[k]; self.__dict__.setdefault('ypos', {})[best[1]] = y   # v48n: CP height (building spots: 3D radius)
        elif tag.startswith("c4_"):
            k = int(tag[3:]); names = getattr(self, "names", [])
            if k >= len(names): return
            name = names[k]; team = struct.unpack_from("<I", raw, 0)[0]; st = struct.unpack_from("<I", raw, 8)[0]
            if team > 2: self.ctx.inc("cp_team_bad"); return
            old = self.owner.get(name)
            if old is not None and old != team:
                self.ctx.inc("cp_changes"); self.ctx.log(f"CPCAP {name} team {old} -> {team} (state {st})")
            self.owner[name] = team; self.state[name] = st

    def owned_by(self, name):
        return self.owner.get(name)
