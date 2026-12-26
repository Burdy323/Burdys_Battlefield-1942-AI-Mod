"""v23: each bot's item list and item selection (Ghidra + live 'items' tool, 2026-10-26 21:37).
Facts (VERIFIED by disassembly; layout confirmed live on 26 bots):
  game soldier = body [sol+0x3C] (vt 0x8EB128). Items: vector [body+0x12C, body+0x130) of item objects; item+0x4C = template,
  name std::string at template+8. Current select index = char body+0x3E8 (-1 = none, e.g. dead). Index -> item id table [body+0x3DC]
  (item id = item+0x48, -1 = empty slot), count [[body+0x4C]+0x38C].
  Berlin kits: 1 knife, 2 pistol, 3 main weapon, 4 grenade / ExpPack, 5 MedPack / Landmine / Binoculars, 6 RepairPack, 11 Detonator.
  enableItem(index) = body vt[0xDC] (0x4F9A00). Input path (0x4B7FC0 -> 0x4F8C40): input slot 13+N (MenuSelectN, N = 1..8) ->
  event 9+N -> enableItem(N) (N = 4 has an extra ExpPack check). Refused while body+0x594 != 0 or the current firearm is busy
  (0x4F6FC0: probably reload/recoil, UNVERIFIED) -> the caller must re-check body+0x3E8 and retry.
  The native plan re-selects items (it has a ChangeWeapon step); the brain runs nplan 1 (native plan skipped for bots under ctl).
seltest2 (21:18): slot 15 switched an AT bot within 0.1 s once; another AT bot never switched (it was probably reloading - UNVERIFIED)."""
import struct

BODY_VT = 0x8EB128
REFRESH_S = 3.0          # re-read item lists (respawns change kits)
SELECT_HOLD_MS = 300     # how long the select slot is held
RETRY_S = 1.0            # re-press when the index has not changed after this long
# s8t509 QUICKSEL. FACT [V 10 Amiens server rounds, ITEMSEL / ITEMRETRY lines]: the game refuses a switch while the held rifle's bolt still moves (W+0x18C > 0: 22-63 refusals a round); the next press came 1.0 s later, a grenade throw gives up after 1.5 s - 4 of 10
# throws that were given up still held the rifle, and the request stayed open afterwards. RULE [D] (switch quicksel): after a refusal the item is asked for again RESEL_S later; who gives up takes his request back (drop)
RESEL_S = 0.3
try:
    from . import switches as _sw509; QUICKSEL_ON = _sw509.flag("quicksel", True)
except Exception: QUICKSEL_ON = True

class Items:
    def __init__(self, ctx):
        self.ctx = ctx
        self.inv = {}        # botIdx -> {"body": int, "names": {index: name}, "cur": int, "t": time}
        self.want = {}       # botIdx -> (index, t_last_press)
        self._q = {}         # pending reads: tag -> (botIdx, step, extra)
        self._last = {}      # botIdx -> time of the last full read
        self.chosen = {}     # v29c: botIdx -> index the brain selected (watched: who changes it back?)
        self._ct = {}        # v29c: botIdx -> last watch read time
        ctx.on("peek i", self._peek); ctx.on("peek y", self._busy); ctx.on("sel ", self._sel)   # v40t   # v40n: refusal facts on re-press (audit B5)
    # ---- reading ----
    def refresh(self, now, budget=2):
        self._bim = {}   # v49u: by_index memo is per loop
        """Start item-list reads for bots not read for REFRESH_S (<= budget per call); current index for selecting bots every tick."""
        for i, b in self.ctx.bots.items():
            if b["kind"] != 2 or not b.get("sol") or int(b["sol"], 16) == 0: continue
            inv = self.inv.get(i)
            if inv and inv.get("sol") != b["sol"]: self.inv.pop(i, None); inv = None   # respawn: new soldier object
            if budget > 0 and now - self._last.get(i, -1e9) > REFRESH_S:
                self._last[i] = now; budget -= 1
                if b.get("person"): self._ask(i, "vt", int(b["sol"], 16), 4, (b["sol"], int(b["sol"], 16)))   # s8t347: a person row's field 4 IS the body (no AI soldier object)
                else: self._ask(i, "sol", int(b["sol"], 16) + 0x3C, 4, b["sol"])
            elif inv and i in self.want: self._ask(i, "cur", inv["body"] + 0x3E8, 4)
            elif inv and i in self.chosen and now - self._ct.get(i, 0) > 0.5: self._ct[i] = now; self._ask(i, "cur", inv["body"] + 0x3E8, 4)
    def _ask(self, i, step, addr, n, extra=None):
        tag = f"i{i}.{step}.{len(self._q) % 997}"; self._q[tag] = (i, step, extra); self.ctx.send(f"peek {tag} {addr:#x} {n:#x}")
    def _peek(self, data):
        p = data.split()
        if len(p) < 4: return
        q = self._q.pop(p[1], None)
        if not q or p[3] == "ERR": return
        i, step, extra = q; raw = bytes.fromhex(p[3]); u = struct.unpack_from("<I", raw, 0)[0] if len(raw) >= 4 else 0
        if step == "sol":
            if u: self._ask(i, "vt", u, 4, (extra, u))
        elif step == "vt":
            if u == BODY_VT: self._ask(i, "hdr", extra[1] + 0x12C, 8, extra)
        elif step == "hdr":
            beg, end = struct.unpack_from("<II", raw, 0)
            n = (end - beg) // 4 if beg and end >= beg else 0
            if 0 < n <= 16: self._ask(i, "vec", beg, 4 * n, extra)
        elif step == "vec":
            objs = struct.unpack_from(f"<{len(raw) // 4}I", raw, 0)
            old = self.inv.get(i); prev = self.by_index(i) if old and old.get("sol") == extra[0] else {}
            # v23b: keep the last complete list while the re-read is in flight (21:41 run: bot14 'no other firearm known' 2 s after a switch)
            self.inv[i] = dict(sol=extra[0], body=extra[1], objs=list(objs), names={}, ids={}, cur=old.get("cur") if prev else None, slots=None, prev=prev)
            for k, o in enumerate(objs): self._ask(i, f"o{k}", o + 0x48, 8, (k, o))
            self._ask(i, "tab", extra[1] + 0x3DC, 4); self._ask(i, "cur", extra[1] + 0x3E8, 4)
        elif step[0] == "o" and step[1:].isdigit():
            inv = self.inv.get(i)
            if not inv: return
            k, o = extra; iid, tpl = struct.unpack_from("<iI", raw, 0); inv["ids"][iid] = k
            if tpl: self._ask(i, f"n{k}", tpl + 8, 0x1C, k)
        elif step[0] == "n" and step[1:].isdigit():
            inv = self.inv.get(i)
            if not inv: return
            n, cap = struct.unpack_from("<II", raw, 0x14)
            if 0 < n <= 48:
                if cap < 16: inv.setdefault("objname", {})[extra] = raw[4:4 + n].decode("ascii", "replace")
                else: self._ask(i, f"l{extra}", struct.unpack_from("<I", raw, 4)[0], n, extra)
        elif step[0] == "l" and step[1:].isdigit():
            inv = self.inv.get(i)
            if inv: inv.setdefault("objname", {})[extra] = raw.decode("ascii", "replace")
        elif step == "tab":
            inv = self.inv.get(i)
            if inv and u: self._ask(i, "slots", u, 4 * 12)
        elif step == "slots":
            inv = self.inv.get(i)
            if inv: inv["slots"] = struct.unpack_from(f"<{len(raw) // 4}i", raw, 0)
        elif step == "cur":
            inv = self.inv.get(i)
            if inv:
                new = struct.unpack_from("<b", raw, 0)[0]; ch = self.chosen.get(i)
                if ch is not None and new != ch[0] and not (i in self.want and self.want[i][0] == new):   # v29c diagnostics
                    import time as _t
                    now = _t.time(); ct = getattr(self.ctx, "ctl_t", {}).get(i); pl = self.ctx.plan.get(i); nm = self.by_index(i)
                    self.ctx.inc("item_undone"); self.chosen.pop(i, None)
                    if self.ctx.rn("item_undone") <= 40:
                        self.ctx.log(f"ITEMCHG bot{i} {ch[0]} {nm.get(ch[0])} -> {new} {nm.get(new)} NOT pressed by the brain, {now - ch[1]:.1f} s after the brain's choice"
                                     f" | plan {pl['state'] if pl else None} | last ctl {'none' if not ct else '%.1f s ago%s' % (now - ct[0], ' (hand-back ms 0)' if ct[1] else '')}")
                inv["cur"] = new
                w = self.want.get(i)                              # v40h (audit a3 B5: bot20 held the Colt it asked for, but the request stayed
                if w is not None and w[0] == new:                 # open because the plan moved on and never called select() again)
                    import time as _t
                    self.want.pop(i, None); self.chosen[i] = (new, _t.time()); self.ctx.inc("item_done_by_read")
    def _sel(self, data):
        """v40t: DLL v81 reply 'sel <bot> <N> cur=.. b26d=.. anim=.. aflags=.. lock594=.. after=..' (gates of exe 0x4F8C40)."""
        p = data.split(); self.ctx.inc("sel_reply")
        if len(p) < 3 or "err" in data: self.ctx.inc("sel_err"); self.ctx.log(f"ITEMSEL {data.strip()}") if self.ctx.stats["sel_err"] <= 10 else None; return
        kv = dict(x.split("=", 1) for x in p[3:] if "=" in x)
        if p[2] == "9" and p[1].isdigit():   # v59z183: the parachute press (air.para_step); DLL v105i adds fall= (falling animation) / chute= (open flag)
            self.ctx.inc("para_sel_reply"); self.ctx.__dict__.setdefault("chute_rep", {})[int(p[1])] = (kv.get("fall"), kv.get("chute"))
            if self.ctx.rn("para_sel_reply") <= 40: self.ctx.log(f"PARASEL bot{p[1]} fall={kv.get('fall')} chute={kv.get('chute')} anim={kv.get('anim')} b26d={kv.get('b26d')}")
            return
        if kv.get("after") == p[2]: self.ctx.inc("sel_ok")
        else:
            self.ctx.inc("sel_refused")
            if QUICKSEL_ON and p[1].isdigit() and int(p[1]) in self.want and str(self.want[int(p[1])][0]) == p[2]: self.__dict__.setdefault("refused", set()).add(int(p[1]))
            if self.ctx.rn("sel_refused") <= 40: self.ctx.log(f"ITEMSEL refused bot{p[1]} item {p[2]} holding {self.current_name(int(p[1]))}: {' '.join(p[3:])}")
    def _busy(self, data):
        p = data.split()
        if len(p) < 4 or p[3] == "ERR": return
        if p[1].startswith("yI") or p[1].startswith("yP"):              # v40q input slots (floats, slot n at +4n; STUCK log layout)
            f = struct.unpack("<30f", bytes.fromhex(p[3])[:120]); i = int(p[1][2:])
            self.ctx.log(f"ITEMRETRY bot{i} input slots {'BEFORE re-press' if p[1][1] == 'P' else 'at press end'}:MenuSelect1-8 (14-21) = {[round(f[k], 2) for k in range(14, 22)]} | Fire(8) {f[8]:.2f} "
                         f"Reload(24) {f[24]:.2f} Lie(28) {f[28]:.2f} Crouch(29) {f[29]:.2f} | ctlx slots held {sorted(self.ctx.__dict__.get('xs', {}).get(i, {}).items())}")
            return
        if p[1].startswith("yW") or p[1].startswith("yT"):              # v40o weapon / template reads
            raw = bytes.fromhex(p[3]); i = int(p[1][2:])
            if p[1].startswith("yW"):
                tpl, t264, sub = struct.unpack_from("<I", raw, 0x4C)[0], struct.unpack_from("<f", raw, 0x264)[0], struct.unpack_from("<I", raw, 0x2D0)[0]
                t18c = struct.unpack_from("<f", raw, 0x18C)[0]   # v40p: exe 0x539A10 with W+0x2D0 == 0 returns W+0x18C; switch allowed iff <= 0 (tpl+0x538 == -1)
                self.__dict__.setdefault("wlock", {})[i] = (t264, sub, t18c); self.ctx.send(f"peek yT{i} {tpl + 0x538:#x} 4")
            else:
                t264, sub, t18c = self.__dict__.get("wlock", {}).get(i, (None, None, None)); tna = struct.unpack_from("<f", raw, 0)[0]
                self.ctx.log(f"ITEMRETRY bot{i} held weapon {self.current_name(i)}: W+0x264 = {t264}, tpl+0x538 (timeToNotAllowChange) = {tna}, "
                             f"W+0x2D0 = {sub if sub is None else hex(sub)}, W+0x18C = {t18c} (exe 0x4F6FC0: tpl+0x538 == -1 -> switch only when W+0x18C <= 0)")
            return
        i, idx = p[1][1:].split("."); i = int(i)
        v = struct.unpack("<I", bytes.fromhex(p[3])[:4])[0]
        self.ctx.log(f"ITEMRETRY bot{i} wants item {idx}, holding {self.current_name(i)} (index {self.current(i)}) | body+0x594 = {v:#x} "
                     f"(enableItem refuses while != 0 - items.py notes) | botrep fire {self.ctx.botrep.get(i, {}).get('fire', '?')}")
    def by_index(self, i):
        """-> {select index: item name} for bot i, or {} while unknown.
        v49u (t97m profile: 549k calls = 477 per loop, the signature hash dominating): memoised per loop (cleared in refresh at the start of tick)."""
        bm = self.__dict__.setdefault("_bim", {}); m_ = bm.get(i)
        if m_ is not None: return m_
        bm[i] = r0 = self._by_index_sig(i); return r0
    def _by_index_sig(self, i):
        inv = self.inv.get(i)
        if not inv: return {}
        if not inv.get("slots"): return inv.get("prev", {})
        on = inv.get("objname", {}); sig = (tuple(inv["slots"]), len(on), hash(frozenset(inv["ids"].items())), id(inv.get("prev")))   # v49j (t96z profile: 354k calls
        c_ = inv.get("_bic")                                                                                       # / 2.1 s): cached per inventory state
        if c_ and c_[0] == sig: return c_[1]
        r_ = self._by_index(inv, on); inv["_bic"] = (sig, r_); return r_
    def _by_index(self, inv, on):
        out = {}
        for ix, iid in enumerate(inv["slots"]):
            k = inv["ids"].get(iid)
            if iid != -1 and k is not None:
                if k not in on: return inv.get("prev", {})     # names still being read
                out[ix] = on[k]
        return out
    def current(self, i):
        inv = self.inv.get(i); return None if not inv else inv.get("cur")
    def current_name(self, i):
        c = self.current(i); return self.by_index(i).get(c) if c is not None else None
    # ---- selecting ----
    def select(self, i, index, now):
        """Ask for item <index>; pressed again every RETRY_S until body+0x3E8 shows it. Returns True once selected."""
        if self.current(i) == index:
            if self.want.pop(i, None) is not None: self.chosen[i] = (index, now)
            return True
        w = self.want.get(i)
        if w and w[0] == index and now - w[1] > RETRY_S and self.ctx.stats.get("item_retry_log", 0) < 30:   # v40n: a refused switch - why?
            inv = self.inv.get(i)
            if inv and inv.get("body"):
                self.ctx.inc("item_retry_log")
                c = inv.get("cur"); sl = inv.get("slots")   # v40o: the held weapon's change lock (exe 0x4F6FC0: firearm class 0x8DCD20 ->
                k = inv["ids"].get(sl[c]) if sl and c is not None and 0 <= c < len(sl) else None   # 0x539810 = W+0x264 - tpl+0x538
                if k is not None and k < len(inv["objs"]):                                          # (tplmap: timeToNotAllowChange) vs 0x539A10)
                    W = inv["objs"][k]; self.ctx.send(f"peek yW{i} {W:#x} 0x2D4")
        if not w or w[0] != index or now - w[1] > (RESEL_S if i in self.__dict__.get("refused", ()) else RETRY_S):
            self.__dict__.setdefault("refused", set()).discard(i)
            if not 1 <= index <= 8: return False          # only events 9+N (N 1..8) map to enableItem(N)
            self.want[i] = (index, now); self.ctx.inc("item_press")
            # v40t (DLL v81): 'sel i N' raises the game's item event 9+N on the body (exe 0x4F8C40) on the game thread. Replaces the
            # MenuSelect ctlx press: a14 showed keys stuck at 1 across re-presses and presses that never reached the slot.
            self.ctx.send(f"sel {i} {index}"); self.ctx.__dict__.setdefault("sel_t", {})[i] = now   # v40u: ab.py item lock after hand-back
        return False
    def drop(self, i, index):
        """s8t509 QUICKSEL: bot i no longer wants item index"""
        if QUICKSEL_ON and (self.want.get(i) or (None,))[0] == index: self.want.pop(i, None); self.ctx.inc("item_want_dropped")
    def flush(self, now):
        """Release select slots whose hold time is over (ctlx value 0)."""
        pr = getattr(self.ctx, "pending_release", {})
        for (i, sl), t in list(pr.items()):
            if now >= t:
                pr.pop((i, sl))
                if (i, sl) in self.__dict__.get("rlog", set()):        # v40q: input slots at the END of a logged re-press (press held SELECT_HOLD_MS)
                    self.rlog.discard((i, sl)); bb = self.ctx.bots.get(i)
                    if bb and bb.get("inp"): self.ctx.send(f"peek yI{i} {int(bb['inp'], 16):#x} 0x78")
                # v40r (a12: bot0 MenuSelect5 stuck at 1, bot30's new press wiped): 'ctlx i sl 0' followed by 'ctlx i -1' in the same batch is
                # handled before the game reads input -> the 0 is never applied (ctlx -1 leaves the last value) and the next press makes no
                # edge (exe 0x4B7FC0 fires item events only for slots flagged changed in input+0xE0). Clear one tick later, not over a press.
                self.ctx.send(f"ctlx {i} {sl} 0"); self.__dict__.setdefault("clr", {})[i] = now + 0.15
        for i, t in list(self.__dict__.get("clr", {}).items()):
            if now >= t:
                self.clr.pop(i)
                if not any(k[0] == i for k in pr): self._clear(i)
    def _clear(self, i):
        self.ctx.send(f"ctlx {i} -1")
        pl = self.ctx.plan.get(i)
        if pl: pl.pop("pose", None); pl.pop("rl", None)     # fight.engage re-sends Crouch/Lie on its next tick; a reload hold restarts
