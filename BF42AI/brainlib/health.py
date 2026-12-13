"""v27: soldier health (VERIFIED 2026-10-27 01:40-01:43, Guadalcanal).
Damage path (static): hit -> 0x4B1030 -> 0x4B0330 -> armor component X = 0x484900(obj) (= dmg row field 8, vt 0x8DC7A8).
  X vt[0x1C] 0x5B7DF0 = [X+0x38] = CURRENT hit points, vt[0x14] 0x77F0C0 = [X+0x3C] = MAX (30 for soldiers); corpses read 9999.
Lookup (0x484900 -> body vt[0x24] 0x4A2990 -> 0x4A29D0): MSVC7 std::map at body+0xB8, head [body+0xBC], node +0 L, +4 P, +8 R,
  +0xC key, +0x10 value, +0x15 isnil; key 0xC4A4 -> X (cast vt[8] returned the same pointer on the live checks: C == X for live
  soldiers; mismatches were old rows of respawned bodies). 'armormap': 42 bots read 0..30 / 30."""
import struct

KEY = 0xC4A4
EVERY_S = 2.0
HOT_S = 0.25   # v37c DESIGN

class Health:
    def __init__(self, ctx, items):
        self.ctx, self.items = ctx, items
        self.hp = {}            # botIdx -> (current, max, time)
        self.comp = {}          # body -> component address
        self._t = 0.0; self._ht = 0.0; self.hot = set(); self.hpbody = {}
        self.drop_fn = None     # s8t327: f(bot, old hp, new hp) on a lower read of the same body (bf42brain _splash_hurt: wounds inside an enemy gun's arc)
        ctx.on("peek x", self._peek)
    def dead(self, j):
        """v37c (user 01:23: brain bots keep shooting a dead enemy): True if bot j's last health read is 0 (or its body reads as a corpse).
        v49u (t97m profile: 1.97M calls = 1708 per loop, 8% of the brain's time): memoised per loop (cleared in tick, entry dropped on a new hp read)."""
        dc = self.__dict__.setdefault("_dc", {}); r = dc.get(j)
        if r is not None: return r
        h = self.hp.get(j); inv = self.items.inv.get(j)
        if inv and self.hpbody.get(j) not in (None, inv.get("body")): r = False   # respawned: the 0 belongs to the old body
        else: r = bool(h and h[0] <= 0.0)
        dc[j] = r; return r
    def tick(self, now):
        self._dc = {}   # v49u: dead() memo is per loop
        if now - self._ht >= HOT_S:                             # v37c: current fight targets every HOT_S (others every EVERY_S)
            self._ht = now
            for i in list(self.hot):
                inv = self.items.inv.get(i); c = inv and self.comp.get(inv["body"])
                if c: self.ctx.send(f"peek x{i}.hp.{inv['body']:x} {c + 0x38:#x} 8")
        if now - self._t < EVERY_S: return
        self._t = now
        for i, inv in list(self.items.inv.items()):
            body = inv["body"]; c = self.comp.get(body)
            if c: self.ctx.send(f"peek x{i}.hp.{body:x} {c + 0x38:#x} 8")
            else: self.ctx.send(f"peek x{i}.head.{body:x} {body + 0xBC:#x} 4")
    def _peek(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        i, step, body = p[1][1:].split("."); i = int(i); body = int(body, 16); raw = bytes.fromhex(p[3])
        self.__dict__.setdefault("_dc", {}).pop(i, None)   # v49u: new read -> recompute dead(i)
        if step == "hp":
            cur, mx = struct.unpack_from("<ff", raw, 0)
            if 0 < mx < 1000:
                old_ = self.hp.get(i)
                if self.drop_fn is not None and old_ is not None and self.hpbody.get(i) == body and cur < old_[0]:
                    try: self.drop_fn(i, old_[0], cur)
                    except Exception: self.ctx.inc("hp_drop_fn_exc")
                self.hp[i] = (cur, mx, __import__("time").time()); self.hpbody[i] = body
            else:
                self.comp.pop(body, None)                         # stale (respawned body) or a corpse (reads 9999, see doc)
                inv = self.items.inv.get(i)
                if inv and inv.get("body") == body: self.hp[i] = (0.0, 30.0, __import__("time").time()); self.hpbody[i] = body; self.ctx.inc("hp_corpse")   # v37c: still this bot's body -> dead
        elif step == "head":
            head = struct.unpack_from("<I", raw, 0)[0]
            if head: self.ctx.send(f"peek x{i}.n{head:x}.{body:x} {head + 4:#x} 4")      # root = head->parent
        elif step.startswith("n"):                                 # got a node pointer to visit (root first)
            head = int(step[1:], 16); nd = struct.unpack_from("<I", raw, 0)[0]
            if nd and nd != head: self.ctx.send(f"peek x{i}.v{head:x}-{nd:x}.{body:x} {nd:#x} 0x18")
        elif step.startswith("v"):
            head, nd = (int(x, 16) for x in step[1:].split("-"))
            if raw[0x15]: return
            l, _, r, k, v = struct.unpack_from("<5I", raw, 0)
            if k == KEY: self.comp[body] = v; self.ctx.send(f"peek x{i}.hp.{body:x} {v + 0x38:#x} 8")
            else:
                nxt = l if KEY < k else r
                if nxt and nxt != head: self.ctx.send(f"peek x{i}.v{head:x}-{nxt:x}.{body:x} {nxt:#x} 0x18")
    def frac(self, i):
        h = self.hp.get(i); return None if not h else max(0.0, min(1.0, h[0] / h[1]))
