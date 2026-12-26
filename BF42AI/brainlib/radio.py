"""v59z42 RADIO (USER 2026-11-08: 'make it so that the bots using the radio chat commands and have them correlate to what's happening on the map
... if a squad needs reinforcements ... they select the "we need reinforcements" radio command and the squad that will come to assist them says
"Roger that". Also, make it so the player can use commands that get picked up on by the ai - such as follow me, take cover, request
reinforcements, request a pick up').
FACTS [V static BF1942.exe, REFERENCE 'RADIO - DLL v103zt']: radio message ids - TEAM radio (team flag 1, the team hears it): 1 ROGER, 2 NEGATIVE,
8 PICKUP, 9 REINFORCEMENT, 10 ANTITANK_SUPPORT, 11 NAVAL_SUPPORT, 12 AIR_SUPPORT, 13 ARTILLERY_READY, 14 APC_SUPPORT, 15 ARMOR_SPOTTED,
16 INFANTRY_SPOTTED, 17 UNIT_SPOTTED, 18 SHIP_SPOTTED, 19 SUBMARINE_SPOTTED, 20 AIRPLANE_SPOTTED, 21 SCOUT_SPOTTED, 59 ARTILLERY_SUPPORT;
LOCAL radio (flag 0, heard nearby): 29 DEFENDING, 30 ATTACKING, 31 ROGER, 32 NEGATIVE, 36 WAIT, 37 FIRE, 38 HOLD_FIRE, 39 FIRE_IN_HOLE, 40 MEDIC,
41 TAKE_COVER, 42 BAIL_OUT, 43 COVER_ME, 44 HOLD_POSITION, 45 GO_FOR_ENEMY_FLAG, 46 FALL_BACK, 47 STICK_TOGETHER, 48 FOLLOW_ME, 49 GO, 51 GET_IN,
52 CHECK_YOUR_SIX, 53 ABANDON_SHIP, 54 NEED_REPAIRS. DLL 'radio <row> <msg> <flag>' sends for a bot; 'radios <seq>' lists every radio message the
server broadcast (sender player id, msg, flag) - the human's too (player id 255, hits.HUMAN_PID).
DESIGN [D]: one message per bot per BOT_GAP_S, one per team per TEAM_GAP_S (a squad leader talks, not the whole squad); a queue of QMAX."""
import math

TEAM = {"roger": 1, "negative": 2, "pickup": 8, "reinforcement": 9, "antitank": 10, "naval": 11, "air": 12, "arty_ready": 13, "apc": 14,
        "armor_spotted": 15, "inf_spotted": 16, "unit_spotted": 17, "ship_spotted": 18, "sub_spotted": 19, "air_spotted": 20, "scout_spotted": 21, "arty": 59}
LOCAL = {"defending": 29, "attacking": 30, "roger_l": 31, "negative_l": 32, "wait": 36, "fire": 37, "hold_fire": 38, "fire_in_hole": 39, "medic": 40,
         "take_cover": 41, "bail_out": 42, "cover_me": 43, "hold": 44, "enemy_flag": 45, "fall_back": 46, "stick": 47, "follow": 48, "go": 49,
         "get_in": 51, "six": 52, "abandon": 53, "repairs": 54}
NAME = {v: k for k, v in TEAM.items()}; NAME.update({v: k for k, v in LOCAL.items()})
POLL_S, SEND_GAP_S, BOT_GAP_S, TEAM_GAP_S, QMAX, QAGE_S = 0.4, 0.7, 6.0, 1.5, 8, 6.0
LOG_MAX = 400
# s8t436 (USER 2026-12-13: 'Make sure the AI knows how to use the ... Requesting Helicopter Support radio calls'). FACT [V Mods/EoD/lexiconAll.dat]: a mod renames the
# stock radio messages in its text file - RADIO_APC_SUPPORT (14) is 'Requesting helicopter support' in EoD, RADIO_SCOUT_SPOTTED (21) 'Enemy helicopter spotted'.
_LEX = {}


def says(ctx, key, word="helicopter"):
    """does this mod's (English) text of radio message `key` (RADIO_...) contain `word`? False when its text file or the entry is missing"""
    mod = str(getattr(ctx, "modname", "") or "bf1942"); k = (mod.lower(), key, word)
    if k not in _LEX:
        import os
        t = ""
        try:
            p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "Mods", mod, "lexiconAll.dat")
            d = open(p, "rb").read(); q = (key + "\0").encode("utf-16-le"); i = d.find(b"\0\0" + q)
            if i >= 0: t = d[i + 2 + len(q):i + 2 + len(q) + 200].decode("utf-16-le", "ignore").split("\0")[0]
        except OSError: pass
        _LEX[k] = word in t.lower(); ctx.log(f"RADIOTEXT {mod} {key}: '{t}'")
    return _LEX[k]


class Radio:
    def __init__(self, ctx, hits, human):
        self.ctx, self.hits, self.human = ctx, hits, human
        self.seq = 0; self.t_poll = 0.0; self.t_send = 0.0; self.q = []; self.last_bot = {}; self.last_team = {}; self.human_cmds = []
        self.heard = []   # (t, bot or 'H', name, team flag) of the last minute - commander / logging
        self.primed = False   # s8t78 audit: the first reply only sets seq (the DLL ring outlives a brain - old orders were replayed at start)
        ctx.on("radios", self._on)

    def say(self, i, key, now, why="", urgent=False):
        """queue radio message key (TEAM / LOCAL name) for bot i -> True if queued"""
        if i is None or key not in TEAM and key not in LOCAL: return False
        b = self.ctx.bots.get(i)
        if not b or b.get("kind") not in (1, 2) or (getattr(self.ctx, "health", None) is not None and self.ctx.health.dead(i)): return False
        t = self.hits.team.get(i)
        if not urgent and (now - self.last_bot.get(i, -1e9) < BOT_GAP_S or now - self.last_team.get(t, -1e9) < TEAM_GAP_S): self.ctx.inc("radio_skip_gap"); return False
        if len(self.q) >= QMAX: self.ctx.inc("radio_skip_q"); return False
        self.last_bot[i] = now; self.last_team[t] = now
        self.q.append((now, i, key, why)); return True

    def tick(self, now):
        if now - self.t_poll >= POLL_S: self.t_poll = now; self.ctx.send(f"radios {self.seq}")
        while self.q and now - self.q[0][0] > QAGE_S: self.q.pop(0); self.ctx.inc("radio_expired")
        if self.q and now - self.t_send >= SEND_GAP_S:
            t0, i, key, why = self.q.pop(0); self.t_send = now
            mid, fl = (TEAM[key], 1) if key in TEAM else (LOCAL[key], 0)
            self.ctx.send(f"radio {i} {mid} {fl}"); self.ctx.inc("radio_sent"); self.ctx.inc("radio_sent_" + key)
            if self.ctx.stats.get("radio_log", 0) < LOG_MAX:
                self.ctx.inc("radio_log"); self.ctx.log(f"RADIO bot{i} t{self.hits.team.get(i)} says {key.upper()} ({mid}, {'team' if fl else 'local'}){' - ' + why if why else ''}")
        self.heard = [h for h in self.heard if now - h[0] < 60.0]

    def _on(self, data):
        p = data.split()
        if len(p) < 2: return
        try: n = int(p[1])
        except ValueError: return
        if not self.primed:
            self.primed = True; self.seq = n; self.ctx.inc("radio_backlog_skipped"); return
        import time as _t
        now = _t.time()
        hp_ = getattr(self.hits, "HUMAN_PID", None) or 255
        ish_ = getattr(self.hits, "is_local_human", None)   # s8t345 (switch humanpid): the tracked human's id; a bot with id 255 (dedicated server) gives no orders
        for q in p[2:]:
            try: sq, tk, pid, msg, fl = (int(v) for v in q.split(","))
            except ValueError: continue
            if sq < self.seq: continue
            name = NAME.get(msg, f"msg{msg}")
            if (ish_(pid) if ish_ is not None else pid == hp_):
                self.human_cmds.append((now, name, fl)); self.heard.append((now, "H", name, fl)); self.ctx.inc("radio_human_" + name)
                self.ctx.log(f"RADIO HUMAN says {name.upper()} ({msg}, {'team' if fl else 'local'})")
            else:
                j = self.hits.pid.get(pid); self.heard.append((now, j, name, fl))
                # v59z95 (Market Garden test 4, USER: 'Radio commands such as get in, get out, etc do not seem to work'. FACT [V log]: not one
                # 'RADIO HUMAN says' line in 33.6 min - no message with the player's id reached the brain): what the DLL's radio list
                # DOES hold is now counted and its first rows logged (a bot's row has a known player id; an unknown id may be the player)
                self.ctx.inc("radio_heard_bot" if j is not None else "radio_heard_unknown_id")
                if j is None and self.ctx.stats["radio_heard_unknown_id"] <= 20: self.ctx.log(f"RADIOHEAR unknown player id {pid} says {name.upper()} ({msg}, flag {fl}) - the player's id is taken as {hp_}")
        self.seq = max(self.seq, n)
