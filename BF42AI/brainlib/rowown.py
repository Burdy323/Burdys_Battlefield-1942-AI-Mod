"""s8t509 ROWOWN (switch rowown): a bot's row that shows another bot's player is the row of a dead man.

FACTS [V Amiens w551-w555, brain logs]: the game gives a dead man's soldier object to the next man who spawns; until the DLL links the dead man's row anew (at his own respawn) that row
shows the other man: his player id, side, place. w555 14:24:40 'rowdup pid 206 on rows bot49,bot50': bot50 (French, dead since 14:24:32) carried the row of the German bot49 for > 6 s,
got a German kit and a German spawn point (11 of 1776 kit choices, 1 of 1296 spawn choices in nine rounds). Worse for everything that is counted: hits.py gave the player id to the two
rows in turn, 500-5900 times a round (pid_from_row), 20-60 changes of side a round (team_changes; bots never change sides) - a hit of that man was booked on either row.
RULE [D]: every row owns the player id it has shown most often this round (OWN_N packets at least). A row that shows an id owned by another row is left out of the packet: the brain sees a
man without a row = dead, as in the first seconds after his death. Not while nobody owns anything yet; if more than ALL_FRAC of the rows disagree with their own ids (a new round, a
new line-up) or one row does for GIVE_UP_S, the ownership is learned anew."""
from . import switches as _sw
ROWOWN_ON = _sw.flag("rowown", True)
OWN_N, ALL_FRAC, ALL_MIN, GIVE_UP_S = 40, 0.4, 8, 60.0   # [D] 40 packets = 2-4 s


class RowOwn:
    def __init__(self, ctx): self.ctx = ctx; self.reset()
    def reset(self):
        self.cnt = {}     # row -> {pid: packets}
        self.own = {}     # row -> pid
        self.row = {}     # pid -> row
        self.since = {}   # row -> since when it shows a foreign id
    def foreign(self, i, pid):
        """does this player belong to another row than i?"""
        j = self.row.get(pid); return ROWOWN_ON and j is not None and j != i
    def _note(self, i, p):
        c = self.cnt.setdefault(i, {}); n = c[p] = c.get(p, 0) + 1
        o = self.own.get(i)
        if o == p or n < OWN_N or (o is not None and c.get(o, 0) >= n): return
        if o is not None and self.row.get(o) == i: del self.row[o]
        self.own[i] = p; self.row[p] = i
    def clean(self, nb, now):
        """takes the rows of dead men that show somebody else out of the packet nb {row: dict} -> how many"""
        if not ROWOWN_ON: return 0
        bad = []; n = 0
        for i, d in nb.items():
            p = d.get("pid")
            if p is None or p < 0 or d.get("person"): continue
            n += 1
            if self.foreign(i, p): bad.append(i)
            else: self._note(i, p); self.since.pop(i, None)
        if not bad: return 0
        if len(bad) >= ALL_MIN and len(bad) > ALL_FRAC * n:
            self.reset(); self.ctx.inc("rowown_relearn"); self.ctx.log(f"ROWOWN {len(bad)} of {n} rows show other players than before - a new line-up, learned anew"); return 0
        k = 0
        for i in bad:
            t0 = self.since.setdefault(i, now)
            if now - t0 > GIVE_UP_S:   # he really is somebody else now
                p = nb[i]["pid"]; j = self.row.pop(p, None); self.own.pop(j, None); self.cnt.pop(j, None); o = self.own.pop(i, None); self.cnt.pop(i, None); self.since.pop(i, None)
                if o is not None and self.row.get(o) == i: del self.row[o]
                self.ctx.inc("rowown_giveup"); continue
            if t0 == now:
                self.ctx.inc("rowown_men")
                if self.ctx.rn("rowown_men") <= 20: self.ctx.log(f"ROWOWN bot{i}: his row shows player {nb[i]['pid']} of bot{self.row[nb[i]['pid']]} - no row until he is linked again")
            del nb[i]; k += 1
        if k: self.ctx.inc("rowown_out", k)
        return k
