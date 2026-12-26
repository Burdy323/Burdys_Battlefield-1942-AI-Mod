"""v59z43 SITUATIONAL KIT CHOICE (USER 2026-11-08: 'For the strategic AI - have it select spawn classes based on the situation. I.e. if a spawn
needs a AT Man, have an AT man spawn at said spawn point, etc.').
FACTS [V static BF1942.exe, REFERENCE 'KIT CHOICE - DLL v103zu']: the spawn builds the kit from key team << 8 + [P+0xB0] in the GameLogic kit map,
filled by the map's Init.con 'game.setKit <team> <index> <template>' (Iwo_Jima [V rfa]: 0 Scout, 1 Assault, 2 AT, 3 Medic, 4 Engineer per team;
the kit templates name their menu role 'setKitName <i> "RESPAWN_AT"' etc. [V Objects.rfa]). DLL 'kits' -> 'kits <team>,<index>,<name> ... end <n>';
'kitpref <row> <index>' -> [P+0xB0] at the bot's next spawn (when that team has the index).
ROLES [D, every map / mod]: a kit's role comes from its template name (token 'AT' / antitank / bazooka / panzer / piat, medic, engineer / sapper /
pioneer, scout / sniper / recon, else assault) and is CONFIRMED by what a bot that spawned with it carries (items: Bazooka / Panzerschreck /
PIAT = at, MedPack = medic, RepairPack = engineer, Binoculars / a sniper rifle = scout, else assault) - a learned role wins over the name.
CHOICE [D]: per squad, a wanted share per role from the situation at the squad's task point; the dead member takes the role with the largest
shortfall among its squad's alive / already-chosen members (a ship post job: engineer - repairs; a plane job: the game's choice).
v59z111 RESTRICTED KITS (USER 2026-11-15, first Forgotten Hope test: 'if any kits are pilot kits, have it so only bots that are planning on
piloting aircraft spawn with that kit. If any of the kits are Crewmen, have it so only bots that are planning on crewing vehicles spawn with
that kit'). FACTS [V Mods/FH objects.rfa + 41 level Init.con, 2026-11-15]: FH spawn kits are 'game.setKit <team> <0-4> <template>'; pilot kits
are named *Pilot* (3USN_Pilot, 1Jap_IJNPilot, 3Jap_PilotNambu: helmet, pistol, knife - Adak, Makin, Iwo Jima, Wake, Midway, Coral Sea,
Bombing the Reich), crew kits *TankCommander* / *Tankofficer* (5German_TankCommanderWalterP38, 3Fre_TankofficerNo2: pistol, knife, RepairPack,
Binoculars - 20 of the 41 co-op levels). No co-op level has both. Every other FH kit carries the kit part 'Chutedisabler'
(ObjectTemplate.OverrideAirMovementInhibitations 1) - the pilot kits (and the paratrooper 'P' kits) do not [U what it does in the game].
RULE [D]: a kit whose template name says pilot / crew (special_of_name) is RESTRICTED - never part of the role shares, never learned by items:
  pilot kit <- the bot's spawn plan is a plane (spawnsel: its job, or a living bot's fresh standing pick - ctx.spawn_plan);
  crew kit  <- its spawn plan is the driver seat of a tank / tank destroyer / APC / artillery piece or of a submarine (a jeep is a taxi - its
               driver fights on foot; a ship post keeps the engineer kit and takes the crew kit only when the team has no engineer kit);
  every other bot always gets a kit preference among the unrestricted kits (never 'the game's choice' while the team has a restricted kit).
The DLL (v104n KITGUARD) covers a spawn the brain has no fresh preference for (the first wave of a round).
Also v59z111: several kits with one role are spread over the bots; a kit whose name gives no role is tried by one bot (PROBE) and learned from
what it carries; item roles take the mod's weapon data for 'anti-armour' (weapons.anti_armour_name) besides the name list.
v59z112 (USER 2026-11-16: 'a bot's decision is more weighted than vanilla BF42 regarding the kit he has (i.e. an assault class is less likely
(but still can) to take a plane even if the opportunity is presented)'; the Chutedisabler 'disables parachutes ... why it's important that a
pilot kit flies a plane'): the kit each bot SPAWNED with comes from the DLL (v104o 'botkits' -> 'botkit <row>,<index> ... end <n>', asked every
BOTKITS_S); bot_kit / kit_class / can_chute answer crew.py (boarding weights, crew.kit_gate) and air.py (no bail-out, no paratrooper drop
without a parachute); which kit has no parachute comes from the mod's files (brainlib/kitdata.py). ctx.kitsel = this object.
v59z113 (USER 2026-11-16, first Forgotten Hope round, Fall Weiss: 'ANTI TANK MEN WERENT SPAWNING AND ENGAGING ENEMY TANKS'. FACTS [V log
00:30-00:56]: 'KITSEL learned t1 kit 2 3German_ATPzB35(p) = at' 7 times and '= assault / scout (name said at, N spawns)' 7 times - the
German AT kit counted as an AT kit in 8 of the 26 minutes (not at all 00:37:49-00:45:39 and from 00:47:49), and with no kit for the role no
AT man is asked for; kitsel_spawned_ok 111 / _other 60: a third of the spawns showed another role than the kit ASKED for, and what a bot
carried was booked on the asked kit. A dead bot has no row in the state packet (spawnsel v59z101) and this loop walked rows only: its kit
never followed its spawn job - 13 of 25 crew-kit spawns were on foot a minute later):
  - a kit's role is learned from the kit the bot HAS (DLL 'botkit'), once per life, and only the role most of its spawns showed;
  - dead bots without a row (ctx.spawn_absent, spawnsel's table) get their pick in the same pass as their spawn job;
  - counters kitsel_got_asked / kitsel_got_other: was the kit the bot spawned with the one last asked for."""
import math
import re
from .spawnsel import ABSENT_S, ABSENT_MAX_S
from .core import person_row   # s8t347

ROLES = ("assault", "at", "medic", "engineer", "scout")
# s8t372 OBJKIT (USER 2026-12-08 Battle of Britain test: 'Every bot should spawn as an engineer on this map and Coral Sea as there is no point to the
# other classes'): in an objective round (brainlib/objmode.py) every bot of both teams asks for the engineer kit (the kit with the RepairPack); no such
# kit -> as before. Planes need no pilot kit there (crew.kit_gate passes). Switch objkit (0 = as before).
try:
    from . import switches as _sw372k; OBJKIT_ON = _sw372k.flag("objkit", True)
except Exception: OBJKIT_ON = True
# s8t506 KITSPARE. FACT [V Amiens u525, after KITGREN / KITGUN]: 50 of 107 French and 38 of 88 German lives were engineers (planned: 18 %, 25-28 % with armour about): BF1918 has no medic and no AT kit, and s8t332 spread the shares of
# missing roles over all others in proportion - engineer 0.33 of 0.90. RULE [D] (switch kitspare): the share of a role the team has no kit for goes to the ordinary soldiers (assault). 0 = as before
from . import switches as _sw506s
KITSPARE_ON = _sw506s.flag("kitspare", True)
BASE = dict(assault=0.40, at=0.05, medic=0.20, engineer=0.18, scout=0.17)   # [D] no special situation; v59z53c AT 0.15 -> 0.05 (USER s8t101: 'AT is really only necessary for enemy tanks and sometimes APC's')
KIT_LVL_MIN_N, KIT_GLOBAL_MIN_N = 50, 200   # [D] v59z69: human spawn kits needed for a level's own shares / for the all-replays shares
ARMOUR_NEAR_M = 350.0     # [D] enemy armour this near the squad's task point / its leader -> more AT
# s8t490 ATCAP. FACT [V soak 12-21 04:48, FH Alpenfestung 'KITSEL ... assault2/3.7 at1/3.3']: AT_MAX is a share of all five roles; a team without medic / engineer / scout kits (FH Allies there: officer, assault, AT, support, crew) divides
# their shares too - 3.3 of 7 men of a squad got the Bazooka (46 of 123 lives in 10 min, 0 hits on soldiers, 3 rockets at tanks). RULE: AT_MAX holds after the missing roles are left out; the rest goes to the other roles. Switch atcap
from . import switches as _sw490k
ATCAP_ON = _sw490k.flag("atcap", True)
def cap_at(w, have):
    """shares w over the roles 'have' (sum 1) with the anti-tank share held at AT_MAX"""
    if not ATCAP_ON or w.get("at", 0.0) <= AT_MAX: return w
    oth = sum(w[r] for r in have if r != "at")
    if oth <= 0.0: return w
    return {r: (AT_MAX if r == "at" else v * (1.0 - AT_MAX) / oth) for r, v in w.items()}
AT_PER_ARMOUR, AT_MAX = 0.08, 0.30   # [D] +share per known enemy tank (v59z53c: was 0.12 / 0.50 - FACT s8t101: the DLL applied AT 34 of 77 kit preferences)
AT_TANK_TYPES = ("VTHeavyTank", "VTLightTank", "VTTankHunter")   # v59z53c: a tank counts 1 ...
AT_LIGHT_TYPES = ("VTApc", "VTArmoredCar")                      # ... an APC / armoured car 0.5; scout cars and artillery 0 (rifles / grenades do)
AT_LIGHT_W = 0.5
# s8t332 (USER FH Foy 21:42: 'Allied Bots disproportionately spawned as bazooka men on the US side despite there not being any armoured targets to shoot -
# emplacement MG's, mortars, etc don't require bazookas'). FACTS [V replay 20261202-214219 + log, r332foy\foy_bazooka]: US bazooka kits 33 % of the
# drops after the only German tank died (76 of 230), 132 of 132 KITSEL picks then had no armour reason; wanted() kept the human AT share 0.22 while any
# crewed HUNT_TYPES vehicle was known (crewed Mortar / Pak40 = VTArtillery, Opelblitz = VTScoutCar) and normalised over medic / scout shares the US
# kit table does not have. Switch atreal (0 = the old shares)
try:
    from . import switches as _sw32k
    ATREAL_ON = _sw32k.flag("atreal", True)
except Exception: ATREAL_ON = True
# s8t367 ENGSHIP (USER 2026-12-08 Wake test: 'engineers are now spawning and permanently staying on destroyers/carriers, despite said destroyers and
# carriers not needing repairs. They should not be spawning on the ships if they don't need repairs, and should be taking the landing crafts into the
# island otherwise'). FACTS [V bf42brain.log 23:49-00:05 Wake, scratchpad t363 engship.py / spawnkit.py]: no ship repair ran (0 'ship repair' lines;
# engineer.SHIPREP spawns only for a ship below 60 % hp); the engineers on the ships came from SHIP POST jobs - _pick gave every post job (a ship's
# gun / AA seat, spawnsel 'post') the engineer kit 'ship post job (repairs)' (bot12 23:49:44, bot45 23:53:42), and a post man holds his seat
# (RELSETTLE / extra post: released only when his team is losing). RULE [D] (switch engship): a post job takes the crew kit (FH tank / ship crew
# kits carry a RepairPack); USER 2026-12-08 ('which in vanilla BF42/mods without a crew kit, should be an engineer kit/whatever kit has a wrench
# so they can repair their own ship'): no crew kit -> the engineer kit (role 'engineer' = the kit with the RepairPack, role_of_items); neither ->
# None (the game's choice, as the old 'no engineer kit' branch); the ship repair job (spawnsel._shiprep, seat 'repair') keeps the engineer kit;
# engineers otherwise spawn by the normal options (landing craft / land). 0 = as before (engineer first, then crew)
try: ENGSHIP_ON = _sw32k.flag("engship", True)
except Exception: ENGSHIP_ON = True
# s8t490 KITRANGE. FACTS [V UNDERFIRE / KITSEL / TGTRANGE lines of the soak 12-21 and the USER round 12-21 00:59]: the men come under fire from 180-250 m in the middle (FH Foy Allies 241 m, Goodwood 204 / 226, Alpenfestung
# 179-216), a grease gun reaches 115 m, a Thompson / Mp40 120-140, the M1A1 180, Garand / K98 / BAR / Bren 305-350 (weapons.ranges). Kits of one role went round by bot number ('1Us_ClosequartersGreasegun' 25 : Garand 16), so
# a third of the riflemen could not answer the fire: 'target 1 at 214 m is beyond the reach of every weapon it carries (115 m)'. RULE [D]: with the distance the team was fired at from in the last 4 min (perception.fight_dist,
# median) known, a man takes a kit of his role whose firearm reaches that far (none does: the farthest); one in KR_MIX keeps the old order (close-quarters guns for the houses). A role whose kits all fall short (engineer with
# a carbine) gives a part of its share to the riflemen who reach. AT kits stay as they are. Fights at close range change nothing. The KITSCORE line counts lives, time on foot and hits per kit. Switch kitrange
KITRANGE_ON = _sw32k.flag("kitrange", True)
KR_MIX, KR_SHARE, KR_LOG_S = 4, 0.6, 120.0
ENG_OWN_ARMOUR = 0.10     # [D] own crewed armour / ships near the task point -> engineers (repairs)
ENG_ENEMY_ARMOUR = 0.05   # [D] enemy armour -> a little more engineer (mines)
ENG_MINE = 0.15           # [D] s8t432 MINEWAY: a vehicle waits for mines to be cleared (brainlib/mineway.py, ctx.mine_clear) -> engineers
ENG_DOOR = 0.15           # [D] v59z198: a standing enemy door to breach near the task (brainlib/breach.py doors_to_breach) -> engineers (Bangalores)
OWN_NEAR_M = 300.0
DEF_SCOUT, ATT_ASSAULT = 0.10, 0.10   # [D] defending (vantage positions, range) -> scouts; attacking -> assault
MEDIC_ENEMY_N, MEDIC_ADD = 5.0, 0.05   # [D] a heavy fight at the point -> medics
KEEP_MARGIN = 0.5         # [D] a chosen role is kept unless another's shortfall is this much larger
SEL_EVERY_S, RESEND_S, KITS_ASK_S, KITS_REASK_S = 1.0, 10.0, 5.0, 120.0
STANDING_S = 8.0          # [D] v59z45: standing kit preference refresh for living bots (the DLL keeps one 30 s)
LEARN_N = 2               # [D] spawns showing a role other than the name's before it replaces the name's
LEARN_AFTER_S = 5.0       # [D] items re-read every 3 s (items.REFRESH_S): learn from a list read in this life
LOG_MAX = 300
AT_ITEMS = ("bazooka", "panzers", "panzerschreck", "panzershreck", "piat", "panzerfaust")
# s8t332 (USER 2026-12-02: 'make sure that the bots know how to use equipment in Forgotten Hope ... such as the Rifle Grenades and AT Rifle Grenades').
# FACTS [V vehicles / weapons / kits_FH.json, stage vehdata gen 11]: role_of_items only knew firearms (weapons.anti_armour_name): 3Jap_AntiTankHEAT
# (Arisaka + ArisakaGrenade: AT rifle grenade, armour share 0.23 mean 3.98, AI Infantry 0) and the satchel tank hunters 4Us_TankhunterGarandSatchel /
# 4German_Tankhunter_WinterK98Satchel read 'assault'. Now an AT launcher / AT grenade / armour-hurting timed charge (itemuse.at_item through
# weapons.anti_armour_item) counts as 'at' after MedPack / RepairPack decided medic / engineer (5US_EngineerM1A1 with Satchel + RepairPack stays
# engineer); mines do not count (FH Fortification kits = Deploy + pistol + Landmine). Switch itemuse (0 = firearms only, the old roles)
try:
    from . import switches as _sw32i
    ITEMUSE_ON = _sw32i.flag("itemuse", True)
except Exception: ITEMUSE_ON = True
try: KITSCOUT_ON, KITGUN_ON = _sw32i.flag("kitscout", True), _sw32i.flag("kitgun", True)   # s8t506: rules at bot_role / pistol_kit
except Exception: KITSCOUT_ON = KITGUN_ON = True
KITGUN_MIX = 12
NAME_KEYS = [("at", ("at", "antitank", "antitanks", "bazooka", "panzerschreck", "panzershreck", "piat", "panzerfaust", "tankhunter")),   # v59z111: FH Tankhunter (rifle + mines / satchels)
             ("medic", ("medic", "medics", "corpsman", "sanitater")),
             ("engineer", ("engineer", "engineers", "eng", "sapper", "pioneer", "pionier")),
             ("scout", ("scout", "sniper", "recon", "marksman", "spotter")),
             ("assault", ("assault", "rifleman", "infantry", "mg", "support", "closequarters", "officer", "captain", "specops", "paratrooper"))]   # v59z111: FH kit names [V objects.rfa: 665 kit templates]
SPECIAL = ("pilot", "crew")   # v59z111 restricted kits (module doc)
PILOT_RE = re.compile(r"pilot|aviator|flieger")
CREW_RE = re.compile(r"crew|tanker|tank_?(?:commander|officer|driver)|panzer_?(?:kommandant|besatzung|fahrer)")
CREW_VEH_ROLES = ("tank", "td", "apc", "arty")   # [D] crew.role of a vehicle whose spawn-job driver takes the crew kit
PLAN_JOB_S, PLAN_STAND_S = 60.0, 20.0   # [D] a spawn plan counts this long: a dead bot's job (= spawnsel.JOB_S) / a living bot's standing pick (refreshed every ~8-10 s)
PROBE_MAX_S = 600.0                     # [D] one bot per kit with an unknown role asks for it at most this long (the kit is learned after LEARN_N spawns that show one role)
GKITS_S, GK_GIVEUP = 3.0, 5              # [D] v59z115: how often the DLL is asked for the kits on the ground; requests without a reply before it stops
GKITS_TILE_S = 1.0                       # [D] s8t339: once the kit list is tiled (brainlib/tilequery.py), up to 8 tiles asked this often
BOTKITS_S = 2.0                         # [D] v59z112: how often the DLL is asked which kit each bot spawned with
SEAT_CHECK_S = 60.0                     # [D] a bot that spawned on a restricted kit is checked this long after: does it sit in such a vehicle? (a job's vehicle stands up to spawnsel.JOB_NEAR_M = 120 m from the spawn point; sim: 92 m walk not done after 25 s)


def special_of_name(name):
    """v59z111: kit template name -> 'pilot' / 'crew' (a restricted kit) or None"""
    if not name or name == "?": return None
    low = name.lower()
    if PILOT_RE.search(low): return "pilot"
    if CREW_RE.search(low): return "crew"
    return None


def role_of_name(name):
    """kit template name -> role or None (tokens split on non-letters and CamelCase: 'UsMarine_AT' -> us marine at)"""
    if not name or name == "?": return None
    toks = [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name)]
    low = name.lower()
    if KITSCOUT_ON and len(toks) > 1 and toks[0] == "eng": toks = toks[1:]   # s8t506: BF1918 'Eng_Soldier' = English, not an engineer
    for role, keys in NAME_KEYS:
        if any(k in toks for k in keys): return role
    if re.search(r"(?:^|_)AT(?=[A-Z0-9_(]|$)", name): return "at"   # v59z111: FH '3Pol_ATM35', '3Rus_ATPTRD' ('AT' runs into the weapon's capitals)
    for role, keys in NAME_KEYS:   # substrings of the long keys only ('at' / 'mg' / 'eng' would match anything)
        if any(len(k) >= 5 and k in low for k in keys): return role
    return None


def role_of_items(names, at=None, item_at=None):
    """carried item names -> role or None while unknown; at(name) -> True when the mod's weapon data says anti-armour (v59z111: Forgotten Hope
    AT rifles PzB35(p) / PTRD / PTRS / Boys / M35 carry no name of the list); s8t332 item_at(name) -> True for a slot >= 4 anti-armour item
    (weapons.anti_armour_item: AT launcher / AT grenade / armour-hurting timed charge), asked after medic / engineer; None = the old roles"""
    if not names: return None
    low = [n.lower() for n in names if n]
    if any(any(a in n for a in AT_ITEMS) for n in low): return "at"
    if any("medpack" in n or "medic" in n for n in low): return "medic"
    if any("repairpack" in n or "wrench" in n for n in low): return "engineer"
    if at is not None:
        try:
            if any(at(n) for n in names if n): return "at"
        except Exception: pass
    if item_at is not None:
        try:
            if any(item_at(n) for n in names if n): return "at"
        except Exception: pass
    if any("binocular" in n or "sniper" in n for n in low): return "scout"
    return "assault"


class KitSel:
    def __init__(self, ctx, health, crew, items, hits):
        self.ctx, self.health, self.crew, self.items, self.hits = ctx, health, crew, items, hits
        self.cmd = None; self.veh = None
        self.weapons = None     # v59z111: set by bf42brain (anti-armour by weapon data for item roles)
        self.guard = True       # v59z111: switch 'kitguard' (set by bf42brain) -> DLL 'kitguard 1|0'
        self.life = {}          # v59z113: bot -> soldier object whose kit has been read (one reading per life)
        # v59z115 KITS ON THE GROUND (DLL v104p 'gkits' / 'kitpick'; crew.kit_detour walks to one): gk = object -> (template, x, y, z), gk_n replies
        # seen, gk_ask requests without a reply (an older DLL never answers: no more questions after GK_GIVEUP), picked = bot -> (template,
        # soldier object) of a kit taken from the ground in this life - it replaces the spawn kit in bot_kit / kit_class / can_chute
        self.gk = {}; self.gk_n = 0; self.gk_ask = 0; self.gk_t = -1e9; self._gkt = -1e9; self.gk_bad = {}; self.picked = {}; self._gk_logged = set()
        ctx.on("gkits ", self._on_gkits)
        self.bk = {}; self.bk_n = 0; self._bkt = -1e9   # v59z112: bot -> kit index it spawned with (DLL 'botkit'), replies seen, last ask
        self.kitdata = {}       # v59z112: kit template (lower) -> {'name', 'items', 'nochute'} (kitdata.load)
        ctx.on("botkit", self._on_botkit)
        self.probe = {}         # v59z111: (team, index) -> [bot that tries the kit, since] for a kit whose name gives no role
        self.pcls = {}          # v59z111: bot -> restricted class of its last standing pick (a changed spawn plan re-picks at once)
        self.spec = {}          # v59z111: bot -> (class, t spawned, plan text) restricted kit asked for this life (seat check after SEAT_CHECK_S)
        self.kits = {}          # team -> {index: (name, name role)}
        self.learned = {}       # (team, index) -> role seen in the inventory of a bot spawned with that kit
        self.choice = {}        # bot -> (role, index, t chosen) for its next spawn
        self.asked = {}         # bot -> (team, index, role, soldier object at death) last requested kit (learning after the spawn)
        self.t_alive = {}       # bot -> first time seen alive in this life
        self.seen = {}          # ((team, index), role) -> spawns that showed this role
        self.stand = {}         # bot -> time of its last standing preference (v59z45)
        self.sent = {}          # bot -> (index, t)
        self._kt = -1e9; self._st = 0.0; self._got = 0.0; self._lg = {}
        self.perc = None; self._reach = {}; self.ks = {}; self.ksp = {}; self._kst = 0.0   # s8t490 KITRANGE: reach per kit; score per (team, kit): [lives, s on foot, hits]
        ctx.on("kits ", self._on)

    # ---------- kit table ----------
    def load_base(self, lvl, here):
        """v59z69 (USER 'Lets do 1-6' - 4 kit mix; FACT [V replay d8hmhsud5e, 665 spawn kits]: Axis medic 27 % / AT 24 / assault 20 / engineer 16 /
        scout 13; Allies AT 35 / medic 27 / engineer 17 / scout 13 / assault 9; BASE here: assault 40 / AT 5 / medic 20 / engineer 18 / scout 17):
        the no-special-situation shares per team = the human spawn kits of this level (replay_learned.json 'kits', KIT_LVL_MIN_N spawns), else
        of all replays (replay_global.json, KIT_GLOBAL_MIN_N), else BASE. Roles by kit name (role_of_name) - any mod."""
        self.base = {}; self._lvl_dir = lvl
        try:
            from .learnstore import replay_learned, replay_global
            lv = replay_learned(lvl, "kits"); gl = replay_global(here, "kits"); src = {}
            for t in (1, 2):
                d = lv.get(str(t)) or {}
                if sum(d.values()) < KIT_LVL_MIN_N: d = gl if sum(gl.values()) >= KIT_GLOBAL_MIN_N else None; src[t] = "all replays" if d else "default"
                else: src[t] = "this level"
                if d:
                    tot = float(sum(d.get(r, 0) for r in ROLES)) or 1.0
                    self.base[t] = {r: max(0.03, d.get(r, 0) / tot) for r in ROLES}
            if self.base: self.ctx.log("KITLEARN base kit shares " + " | ".join(f"t{t} ({src[t]}): " + " ".join(f"{r} {v:.2f}" for r, v in self.base[t].items()) for t in sorted(self.base)))
        except Exception as e_: self.ctx.log(f"KITLEARN load failed {e_!r}")
        if self.kits: self._save_table(self.kits)   # s8t306: a table that came before the level folder was known
    def _on(self, data):
        p = data.split(); tab = {}
        for q in p[1:]:
            if q == "end": break
            a = q.split(",", 2)
            if len(a) != 3: continue
            try: t, k = int(a[0]), int(a[1])
            except ValueError: continue
            tab.setdefault(t, {})[k] = (a[2], special_of_name(a[2]) or role_of_name(a[2]))   # v59z111: restricted kits first
        if not tab: self.ctx.inc("kitsel_table_empty"); return
        new = tab != self.kits; self.kits = tab; self._got = self._kt
        if new: self._save_table(tab)
        if new:
            self.learned = {k: v for k, v in self.learned.items() if k[0] in tab and k[1] in tab[k[0]]}
            self.ctx.log("KITSEL kits " + " | ".join(f"t{t}: " + ", ".join(f"{k} {n} ({r or '?'})" for k, (n, r) in sorted(v.items())) for t, v in sorted(tab.items())))
            sp_ = [f"t{t} kit {k} {n} = {r.upper()} only" for t, v in sorted(tab.items()) for k, (n, r) in sorted(v.items()) if r in SPECIAL]
            nc_ = [f"t{t} {n}" for t, v in sorted(tab.items()) for k, (n, r) in sorted(v.items()) if (self.kitdata.get(n.lower()) or {}).get("nochute")]
            if nc_: self.ctx.log(f"KITSEL kits WITHOUT a parachute (v59z112, kit files): {', '.join(nc_)} - their bots never bail out to parachute and fly no paratrooper drop")
            if sp_: self.ctx.log("KITSEL restricted kits (v59z111: pilot kit <- a plane spawn plan, crew kit <- a tank / TD / APC / artillery / sub driver plan): " + "; ".join(sp_))

    def _save_table(self, tab):
        """s8t306 (USER 2026-11-29: 'Lets teach the sim these things now'): the level's kit table as the game reports it (team -> kit template names by
        index) -> Maps/<level>/kit_table.json - the simulator (tools/sim/fakedll.py) gives its soldiers these kits (contents from kits_<mod>.json, slots
        from the item data): Bangalores / satchels, so its breaches run as in the game"""
        d_ = getattr(self, "_lvl_dir", None)
        if not d_: return
        try:
            import json as _j, os as _o
            out = {str(t): [tab[t][k][0] for k in sorted(tab[t])] for t in sorted(tab)}
            fp = _o.path.join(d_, "kit_table.json")
            try: old = _j.load(open(fp))
            except (OSError, ValueError): old = None
            if (old or {}).get("kits") != out:
                _j.dump({"kits": out, "_source": "brainlib/kitsel.py: the DLL's kit table (team -> kit names by index)"}, open(fp, "w"), indent=1)
        except Exception as e_: self.ctx.log(f"KITSEL kit table not saved {e_!r}")

    # ---------- v59z112: the kit a bot has ----------
    def load_kitdata(self, here):
        try:
            from . import kitdata, level as _lv
            self.kitdata = kitdata.load(here, list(_lv.CURRENT.get("chain") or []), self.ctx.log)
        except Exception as e_: self.kitdata = {}; self.ctx.log(f"KITDATA load failed {e_!r} - every kit counts as 'parachute unknown'")
    def _on_botkit(self, data):
        tab = {}
        for q in data.split()[1:]:
            if q == "end": break
            a = q.split(",")
            try: tab[int(a[0])] = int(a[1])
            except (ValueError, IndexError): continue
        self.bk = tab; self.bk_n += 1
        if self.bk_n == 1: self.ctx.log(f"KITSEL the DLL reports the kit of {len(tab)} bots (v104o botkit)")
    def _on_gkits(self, data):
        import time
        tab = {}; now_ = time.time(); rep_ = None; tq_ = self.__dict__.get("gtq"); bad_ = False
        if tq_ is not None:   # s8t339 (brainlib/tilequery.py): whole circle or quadtree tiles
            self._gtq0 = tq_; self._gtq_off = None
            try: rep_ = tq_.reply(data, now_)
            except Exception as e_: rep_ = None; bad_ = True; self.ctx.inc("kq_exc"); (self.ctx.stats.get("kq_exc", 0) <= 3) and self.ctx.log(f"KITQ reply failed {e_!r}")
        for line in data.splitlines():
            q = line.split()
            if len(q) < 6 or q[0] != "K": continue
            try: tab[q[1]] = (q[2], float(q[3]), float(q[4]), float(q[5]))
            except ValueError: continue
        if rep_ is not None:   # review s8t339: complete whole-map replies through merge too (seen times / home tiles reset)
            try: tab = tq_.merge(self.gk, tab, rep_, now_, lambda k: (k[1], k[3]))
            except Exception as e_: self.ctx.inc("kq_exc"); (self.ctx.stats.get("kq_exc", 0) <= 3) and self.ctx.log(f"KITQ merge failed {e_!r}"); tab = {**self.gk, **tab}
        elif bad_:   # second review: a reply the tile code could not read is merged and does not make the list 'fresh'
            self.gk = {**self.gk, **tab}; self.gk_ask = 0; return
        elif tq_ is None and "gtq" in self.__dict__ and ("gkits err" in data or "found=" not in data):   # review s8t339: the breaker switched the tiles off -
            self.ctx.inc("kq_keep_err"); self.gk_ask = 0; return                                     # an err / cut reply keeps the list and its time (no 'fresh' empty list)
        elif tq_ is None and self.__dict__.get("_gtq0") is not None:   # second review: tile replies in flight when the breaker tripped - merged, not 'fresh', for 3 s
            if self.__dict__.get("_gtq_off") is None: self._gtq_off = now_
            if now_ - self._gtq_off < 3.0: self.gk = {**self.gk, **tab}; self.gk_ask = 0; self.ctx.inc("kq_inflight"); return
        self.gk = tab; self.gk_n += 1; self.gk_ask = 0; self.gk_t = now_
        for o, k in tab.items():
            sp = special_of_name(k[0])
            if sp and (k[0], round(k[1] / 20), round(k[3] / 20)) not in self._gk_logged and len(self._gk_logged) < 60:
                self._gk_logged.add((k[0], round(k[1] / 20), round(k[3] / 20)))
                d = (self.kitdata or {}).get(k[0].lower())
                self.ctx.log(f"KITGROUND {sp} kit {k[0]} lies at ({k[1]:.0f},{k[3]:.0f}) - parachute: {'unknown (not in the kit data)' if d is None else 'no' if d.get('nochute') else 'yes'}")
    def watch(self, obj, x, z, until):
        """s8t339 review: a kit whose pick-up key was just pressed - its tiles are asked first until 'until' (kitpick and crew.kit_detour)"""
        self.__dict__.setdefault("gk_watch", {})[obj] = (x, z, until)
    def kit_fresh_t(self, x, z, obj=None):
        """s8t339: time of the last complete ground-kit reply that covered (x, z) - a pick-up check needs a list of that spot newer than
        the key press (with tiles, gk_t is only the newest reply of any tile). Second review: with the kit's object -> its home tile's
        (the only reply that can drop it); whole mode -> the send time of the last complete reply"""
        tq_ = self.__dict__.get("gtq")
        if tq_ is None: return self.gk_t
        try: return tq_.fresh_t(x, z, obj)
        except Exception: return self.gk_t
    def ground_kits(self, cls, now):
        """-> [(object, template, x, z)] of kits of class cls ('pilot' / 'crew') lying on the ground that HAVE a parachute by the kit files"""
        out = []
        for o, k in self.gk.items():
            if special_of_name(k[0]) != cls or now < self.gk_bad.get(o, 0.0): continue
            d = (self.kitdata or {}).get(k[0].lower())
            if d is None or d.get("nochute"): continue
            out.append((o, k[0], k[1], k[3]))
        return out
    def set_picked(self, i, name, sol):
        self.picked[i] = (name, sol); self.ctx.inc("kitsel_picked")
    def bot_kit(self, i):
        """-> (index, template name, 'pilot' | 'crew' | None) of the kit bot i spawned with, None while the DLL has not reported it"""
        pk = self.picked.get(i)   # v59z115: a kit taken from the ground in this life (index None)
        if pk is not None:
            if (self.ctx.bots.get(i) or {}).get("sol") == pk[1]: return (None, pk[0], special_of_name(pk[0]))
            self.picked.pop(i, None)
        k = self.bk.get(i)
        e = (self.kits.get(self.hits.team.get(i)) or {}).get(k) if k is not None else None
        return (k, e[0], e[1] if e[1] in SPECIAL else None) if e else None
    def kit_class(self, i):
        """-> 'pilot' / 'crew' / 'other', None while unknown"""
        bk = self.bot_kit(i)
        return (bk[2] or "other") if bk else None
    def has_class(self, t, cls): return any(r == cls for _, r in (self.kits.get(t) or {}).values())
    def can_chute(self, i):
        """-> True / False by the mod's kit files (kitdata: a kit part with OverrideAirMovementInhibitations = no parachute), None while the
        bot's kit or the mod's kit data is unknown"""
        bk = self.bot_kit(i)
        d = self.kitdata.get(bk[1].lower()) if (bk and self.kitdata) else None
        return None if d is None else not d.get("nochute")
    def team_anychute(self, t):
        """s8t430 CHUTENONE: True when some spawn kit of team t has a parachute (an unknown kit counts as one)"""
        ks_ = list((self.kits.get(t) or {}).values())
        return not ks_ or any(not (self.kitdata.get(n.lower()) or {}).get("nochute") for n, _ in ks_)
    def team_nochute(self, t):
        """True when a spawn kit of team t has no parachute (then a bot whose kit is unknown is not sent on a paratrooper drop)"""
        return any((self.kitdata.get(n.lower()) or {}).get("nochute") for n, _ in (self.kits.get(t) or {}).values())

    def role_kits(self, t, role):
        """-> the kit indices of team t with this role (rules at role_idx)"""
        tk = self.kits.get(t) or {}
        if role in SPECIAL: return [k for k in sorted(tk) if tk[k][1] == role]
        return [k for k in sorted(tk) if tk[k][1] not in SPECIAL and self.learned.get((t, k)) == role] + [k for k in sorted(tk) if tk[k][1] not in SPECIAL and (t, k) not in self.learned and tk[k][1] == role]
    def role_idx(self, t, role, i=None):
        """-> kit index of team t with this role (learned role first, then the name), or None. v59z111: a restricted kit (SPECIAL) answers
        only to its own class; several kits with one role are spread over the bots by index i"""
        ks = self._armed(t, self.role_kits(t, role), i)
        if not ks: return None
        return ks[i % len(ks)] if isinstance(i, int) else ks[0]
    # s8t506 KITGUN. RULE [D] (switch kitgun; facts at itemuse.KITGREN_ON): a kit whose best gun is a pistol (BF1918 officers) is taken only by one man in KITGUN_MIX while the role has a kit with a rifle or machine gun. 0 = as before
    def pistol_kit(self, name):
        """True: the best firearm of this kit is a pistol; None while its items are unknown"""
        k = (name or "").lower(); c = self.__dict__.setdefault("_pk", {})
        if k in c: return c[k]
        d = (self.kitdata or {}).get(k); db = getattr(self.weapons, "db", None)
        if not d or not db: return None
        from .kitpick import gun_tier
        low = {n.lower(): n for n in db}; g = [gun_tier(db.get(low.get(it.lower(), ""))) for it in d.get("items") or ()]; g = [q for q in g if q is not None]
        c[k] = bool(g) and max(g) <= 0.3
        return c[k]
    def _armed(self, t, ks, i=None):
        if not KITGUN_ON or len(ks) < 2 or (isinstance(i, int) and i % KITGUN_MIX == KITGUN_MIX - 1): return ks
        tk = self.kits.get(t) or {}; g = [k for k in ks if not self.pistol_kit(tk[k][0])]
        if g and len(g) < len(ks): self.ctx.inc("kitsel_kitgun")
        return g or ks

    # ---------- s8t490 KITRANGE (rule at KITRANGE_ON) ----------
    def kit_reach(self, name):
        """-> how far the best firearm of a kit template reaches (m), None while its items / weapon data are unknown"""
        k = (name or "").lower()
        if k in self._reach: return self._reach[k]
        d = (self.kitdata or {}).get(k); w = self.weapons; db = getattr(w, "db", None)
        if not d or not db: return None
        from .weapons import ranges, model_inputs
        low = self.__dict__.setdefault("_dblow", {})
        if len(low) != len(db): low.clear(); low.update({n.lower(): n for n in db})
        best = None
        for it in d.get("items") or ():
            n = low.get(it.lower()); q = db.get(n) if n else None
            if not isinstance(q, dict) or not q.get("velocity") or self._at(n): continue
            r = ranges(model_inputs(q), getattr(w, "view", None))
            if r is not None and (best is None or r[1] > best): best = r[1]
        self._reach[k] = best
        return best
    def _fight_d(self, t, now): return self.perc.fight_dist(t, now) if (KITRANGE_ON and self.perc is not None and hasattr(self.perc, "fight_dist")) else None
    def _role_reach(self, t, role):
        """-> {kit index: reach} of the role's kits, {} when one is unknown"""
        tk = self.kits.get(t) or {}; R = {k: self.kit_reach(tk[k][0]) for k in self.role_kits(t, role)}
        return R if R and all(r is not None for r in R.values()) else {}
    def kit_for(self, t, role, i, now):
        """role_idx, with the fighting distance: a kit of the role that reaches it"""
        k0 = self.role_idx(t, role, i); D = self._fight_d(t, now)
        if k0 is None or D is None or role == "at" or role in SPECIAL or i % KR_MIX == 0: return k0
        R = self._role_reach(t, role)
        if KITGUN_ON and R: a_ = self._armed(t, list(R), i); R = {k: R[k] for k in a_}
        if len(R) < 2: return k0
        ok = [k for k in R if R[k] >= D] or [max(R, key=R.get)]
        k = k0 if k0 in ok else ok[(i // 2) % len(ok)]
        if k != k0: self.ctx.inc("kitsel_kr_swap")
        return k
    def _kr_shares(self, w, t, now, why):
        """a role whose guns all fall short of the fighting distance gives part of its share to the riflemen who reach it"""
        D = self._fight_d(t, now)
        if D is None: return
        a = self._role_reach(t, "assault")
        if not a or max(a.values()) < D: return
        for r in ("engineer", "medic"):
            q = self._role_reach(t, r)
            if q and max(q.values()) < D and w.get(r): m = w[r] * (1.0 - KR_SHARE); w[r] -= m; w["assault"] += m; self.ctx.inc("kitsel_kr_share")
        why.append(f"fired at from {D:.0f} m")
    def _score(self, i, b, t, now):
        """KITSCORE: lives, time on foot and hits on soldiers per spawn kit"""
        bk = self.bot_kit(i)
        if bk is None or now - self.t_alive.get(i, now) < 4.0: return
        s = self.ks.setdefault((t, bk[1]), [0, 0.0, 0]); p = self.ksp.get(i); h = self.hits.by_bot.get(i, 0)
        if p is None or p[0] != b.get("sol"): s[0] += 1
        elif b.get("veh") in (None, "0x00000000", "0") and i not in (getattr(self.hits, "gunners", None) or {}): s[1] += min(3.0, now - p[1]); s[2] += h - p[2]
        self.ksp[i] = (b.get("sol"), now, h)
        if now - self._kst >= KR_LOG_S:
            self._kst = now
            self.ctx.log("KITSCORE " + " | ".join(f"t{q[0]} {q[1]}: {v[0]} lives {v[1]:.0f} s on foot {v[2]} hits = {60.0 * v[2] / max(1.0, v[1]):.2f} / min, reach {self.kit_reach(q[1]) or 0:.0f} m" for q, v in sorted(self.ks.items())))
    def _at(self, name):
        w = self.weapons
        return bool(w.anti_armour_name(name)) if w is not None else False

    def _item_at(self, name):
        """s8t332: kit-role anti-armour of a slot >= 4 item (weapons.anti_armour_item with the Vehicles item data: self.veh, else crew.veh)"""
        w = self.weapons
        if w is None or not hasattr(w, "anti_armour_item"): return False
        return bool(w.anti_armour_item(name, self.veh if self.veh is not None else getattr(self.crew, "veh", None)))

    def _items_role(self, i):
        return role_of_items(list(self.items.by_index(i).values()), self._at, self._item_at if ITEMUSE_ON else None) if self.items else None

    def has_special(self, t): return any(r in SPECIAL for _, r in (self.kits.get(t) or {}).values())

    def plan_class(self, i, now):
        """v59z111 -> ('pilot' | 'crew' | None, text): the restricted kit class this bot's spawn plan earns (module doc). The plan is
        spawnsel's: ctx.spawn_plan[i] = (root, seat, kind, t, job) - a dead bot's job (seat reserved) or a living bot's standing pick"""
        pl = (self.ctx.__dict__.get("spawn_plan") or {}).get(i)
        if not pl or now - pl[3] > (PLAN_JOB_S if pl[4] else PLAN_STAND_S): return None, ""
        kind = pl[2]; how = "job" if pl[4] else "standing pick"
        if kind == "plane": return "pilot", f"plane {how}"
        if kind == "sub": return "crew", f"submarine {how}"
        if kind == "veh":
            v = None
            try: v = self.crew.veh.v.get(pl[0])
            except Exception: v = None
            ro = self.crew.role(v) if v else None
            if ro in CREW_VEH_ROLES: return "crew", f"{(v or {}).get('name')} ({ro}) driver {how}"
        return None, ""

    def bot_role(self, i):
        """role of an alive bot from its items (None while unknown), else its chosen role while dead / not yet read"""
        if not self.health.dead(i):
            r = self._items_role(i)
            if r == "scout" and KITSCOUT_ON:   # s8t506 KITSCOUT. FACT [V Amiens u516]: 'scout17/1.6' with 8 scouts in the whole round: living officers carry binoculars and counted as scouts, so the assault share never filled and
                k_ = (getattr(self, "bk", None) or {}).get(i); nr = (self.kits.get(self.hits.team.get(i)) or {}).get(k_, ("?", None))   # the next dead man got the officer kit again. RULE [D] (switch kitscout): as in the learning below
                if nr[1] == "assault" and not any("sniper" in (n_ or "").lower() for n_ in self.items.by_index(i).values()): r = "assault"
            if r: return r
        c = self.choice.get(i)
        return c[0] if c else None

    # ---------- situation ----------
    def wanted(self, t, s, now):
        """-> ({role: share}, why) for squad s (None = the team as a whole)"""
        hb_ = (getattr(self, "base", None) or {}).get(t); w = dict(hb_ or BASE); why = ["human kit mix"] if hb_ else []
        task = s.get("task") if s else None
        self._kr_shares(w, t, now, why)   # s8t490
        cpd = (self.cmd.nav.cps or {}) if self.cmd else {}
        ref = []
        if task and task[1] in cpd: ref.append((cpd[task[1]][0], cpd[task[1]][1]))
        L = s.get("leader") if s else None
        if L is not None and self.cmd and self.cmd._foot(L): ref.append((self.ctx.bots[L]["x"], self.ctx.bots[L]["z"]))
        if ATREAL_ON and self.cmd and hb_ and not ref:   # s8t332: no task point / leader to measure from - the human AT share only with enemy armour known
            if not any(v.get("vtype") in AT_TANK_TYPES + AT_LIGHT_TYPES for v in self.cmd._enemy_vehicles(t, now)):
                w["at"] = BASE["at"]; why.append("no enemy armour known")
        if self.cmd and ref:
            from .vehicles import HUNT_TYPES
            ev = [v for v in self.cmd._enemy_vehicles(t, now) if v.get("vtype") in HUNT_TYPES]
            na = sum((1.0 if v.get("vtype") in AT_TANK_TYPES else AT_LIGHT_W if v.get("vtype") in AT_LIGHT_TYPES else 0.0)
                     for v in ev if min(math.hypot(v["x"] - a, v["z"] - b) for a, b in ref) < ARMOUR_NEAR_M)
            if na > 0:
                # s8t332: 5 % + 8 % per tank (USER s8t101 rule), no longer floored by the human share (max(0.22, ...) made 1 tank = no tank)
                w["at"] = min(AT_MAX, BASE["at"] + AT_PER_ARMOUR * na) if ATREAL_ON else max(w["at"], min(AT_MAX, BASE["at"] + AT_PER_ARMOUR * na))
                w["engineer"] += ENG_ENEMY_ARMOUR; why.append(f"{na:g} enemy armour")
            elif ATREAL_ON and hb_:   # s8t332: crewed mortars / Pak40s (VTArtillery) and trucks (VTScoutCar) are not armour: the base AT share
                arm_ = [v for v in ev if v.get("vtype") in AT_TANK_TYPES + AT_LIGHT_TYPES]
                w["at"] = BASE["at"]; why.append("no enemy armour near" if arm_ else "no enemy armour known")
            elif hb_ and not ev: w["at"] = BASE["at"]; why.append("no enemy armour known")   # v59z69: the human AT share only while the team knows of enemy armour (USER s8t101)
            try:
                own = [v for v, d in self.cmd._own_vehicles(t, ("tank", "td", "apc", "arty", "carrier", "destroyer", "battleship"))
                       if min(math.hypot(v["x"] - a, v["z"] - b) for a, b in ref) < OWN_NEAR_M]
            except Exception: own = []
            if own: w["engineer"] += ENG_OWN_ARMOUR; why.append(f"{len(own)} own vehicles")
            p = (self.cmd.pic.get(t) or {}).get(task[1]) if task else None
            if p and p.get("enemy", 0) >= MEDIC_ENEMY_N: w["medic"] += MEDIC_ADD; why.append(f"{p['enemy']:.0f} enemies at the point")
        mq_ = {r["root"] for r in (self.ctx.__dict__.get("mine_clear") or {}).values() if r["team"] == t and now - r["t"] < 15.0 and now - r["t0"] > 8.0}   # s8t432 MINEWAY
        if mq_: w["engineer"] += ENG_MINE; why.append(f"{len(mq_)} vehicle(s) held up by mines")
        br_ = getattr(self.ctx, "breach", None)   # v59z198: doors to blow before the attack can go on (FH Omaha Charlie bunker doors)
        if br_ is not None:
            try:
                nd_ = br_.doors_to_breach(t, ref or None)
                if nd_: w["engineer"] += ENG_DOOR; why.append(f"{nd_} enemy door{'s' if nd_ > 1 else ''} to breach")
            except Exception: self.ctx.inc("kitsel_breach_exc")
        if task and task[0] == "defend": w["scout"] += DEF_SCOUT; w["assault"] = max(0.05, w["assault"] - DEF_SCOUT / 2); why.append("defending")
        elif task and task[0] == "attack": w["assault"] += ATT_ASSAULT; w["scout"] = max(0.05, w["scout"] - ATT_ASSAULT / 2); why.append("attacking")
        tot = sum(w.values()); w = {r: v / tot for r, v in w.items()}
        return w, ", ".join(why) or "no special situation"

    def _pick(self, i, t, now):
        if OBJKIT_ON and getattr(self.ctx, "objmode", None) is not None:   # s8t372 OBJKIT (rule at OBJKIT_ON): objective rounds - the wrench kit for all
            k = self.role_idx(t, "engineer", i)
            if k is not None: self.ctx.inc("kitsel_objkit"); return ("engineer", k, "objective round (engineer for everyone)")
        cls, ptxt = self.plan_class(i, now)   # v59z111: a restricted kit only on its spawn plan
        if cls:
            k = self.role_idx(t, cls, i)
            if k is not None: return (cls, k, ptxt)
        spec_ = self.has_special(t)
        jb = (self.ctx.__dict__.get("spawn_job") or {}).get(i); noeng_ = False
        if jb and now - jb[3] < 60.0:
            if jb[2] == "post" and ENGSHIP_ON and jb[1] != "repair":   # s8t367 ENGSHIP (rule at ENGSHIP_ON): a gun post takes the crew kit first
                k = self.role_idx(t, "crew", i)
                if k is not None: return ("crew", k, "ship post job (crew kit)")
                k = self.role_idx(t, "engineer", i)   # no crew kit (base game / most mods): the wrench kit - he repairs his own ship
                if k is not None: self.ctx.inc("kitsel_post_wrench"); return ("engineer", k, "ship post job (no crew kit: wrench kit for own-ship repairs)")
                noeng_ = True; self.ctx.inc("kitsel_post_noeng")
                if not spec_: return None
            elif jb[2] == "post":
                k = self.role_idx(t, "engineer", i)
                if k is not None: return ("engineer", k, "ship post job (repairs)")
                k = self.role_idx(t, "crew", i)   # v59z111: no engineer kit - a ship post is a crew seat
                if k is not None: return ("crew", k, "ship post job (no engineer kit)")
                if not spec_: return None
            if jb[2] == "plane" and not spec_: return ("game", -1, "plane job")   # v59z111: with a restricted kit in the team the game's choice is never used
        tk_ = self.kits.get(t) or {}
        # v59z111 PROBE (FACT [V Mods/FH Init.con]: names like '3german_atpzb35(p)', '5USMC_RandomM1CarbineWinchester', 'GB_SpecOpsStenMk5' give no
        # role, and a kit without a role was never chosen, so never learned): ONE bot per such kit asks for it (standing preference and at its
        # death) until LEARN_N of its spawns showed one role by what it carries, at most PROBE_MAX_S
        mine_ = {k for (t2, k), pr in self.probe.items() if t2 == t and pr[0] == i}
        for k in sorted(tk_):
            if tk_[k][1] is not None or (t, k) in self.learned: continue
            pr = self.probe.get((t, k))
            if pr is None or (pr[0] != i and (pr[0] not in self.ctx.bots or self.hits.team.get(pr[0]) != t) and now - pr[1] < PROBE_MAX_S):
                if mine_ and k not in mine_: continue   # one kit per bot
                pr = self.probe[(t, k)] = [i, pr[1] if pr else now]; mine_.add(k); self.ctx.inc("kitsel_probe_bots")
            if pr[0] == i and now - pr[1] < PROBE_MAX_S:
                return ("probe", k, f"kit {k} {tk_[k][0]}: its name gives no role - this bot tries it to read what it carries")
        s = self.cmd.squad_of(i) if self.cmd else None
        mem = list(s["members"]) if s else [j for j, b in self.ctx.bots.items() if b.get("kind") in (1, 2) and self.hits.team.get(j) == t]
        w, why = self.wanted(t, s, now)
        cnt = {r: 0 for r in ROLES}
        for m in mem:
            if m == i: continue
            r = self.bot_role(m)
            if r in cnt: cnt[r] += 1
        n = max(1, len(mem))
        short = {r: w[r] * n - cnt[r] for r in ROLES if self.role_idx(t, r) is not None}; tgt_ = {r: w[r] * n for r in ROLES}; rare_ = []
        if ATREAL_ON and short:
            # s8t332 (Foy: no medic / scout kit on the US side - their 32 % went to the largest remainder, often AT): the shares of the roles WITH a
            # kit, normalised; a role whose squad target is under one man (AT at 5 %) is counted over the whole team, else every 5-7 man squad
            # rounds it up to a full man (kitsim: AT 28-39 % -> ~9 % with no armour) [D]
            if KITSPARE_ON and "assault" in short: w = dict(w, assault=w["assault"] + sum(w[r] for r in ROLES if r not in short))   # s8t506 KITSPARE
            ws_ = sum(w[r] for r in short) or 1.0; w = cap_at({r: (w[r] / ws_ if r in short else 0.0) for r in ROLES}, short)   # s8t490 ATCAP
            short = {r: w[r] * n - cnt[r] for r in short}; tgt_ = {r: w[r] * n for r in ROLES}
            rare_ = [r for r in short if w[r] * n < 1.0]
            if rare_:
                team_ = [j for j, bj in self.ctx.bots.items() if bj.get("kind") in (1, 2) and self.hits.team.get(j) == t and j != i]
                tc_ = {r: 0 for r in rare_}
                for j in team_:
                    rj = self.bot_role(j)
                    if rj in tc_: tc_[rj] += 1
                # [D] review s8t332: dead bots with no row (ctx.spawn_absent) count too, by their chosen role - else their AT man is missing
                # from the team count while they wait and a second bot takes the rare role
                for j, rec in list((self.ctx.__dict__.get("spawn_absent") or {}).items()):
                    if j == i or j in self.ctx.bots or rec[0] != t or now - rec[2] > ABSENT_MAX_S: continue
                    team_.append(j); rj = (self.choice.get(j) or (None,))[0]
                    if rj in tc_: tc_[rj] += 1
                for r in rare_:
                    tgt_[r] = w[r] * (len(team_) + 1); short[r] = tgt_[r] - tc_[r]
                    if short[r] < 0.5: short[r] = min(short[r], -0.01)   # a rare role only on a real team shortfall
                cnt.update({r: tc_[r] for r in rare_})
        if not short:
            # v59z111: no kit with a known role - with a restricted kit in the team every bot still gets a preference: any unrestricted kit
            free_ = [k for k in sorted(tk_) if tk_[k][1] not in SPECIAL]
            return ("other", free_[i % len(free_)], "no kit with a known role: any unrestricted kit") if (spec_ and free_) else None
        if noeng_: why = (why + ", " if why else "") + "ship post job (no crew / wrench kit)"   # s8t367 ENGSHIP (review: no engineer kit in this team - nothing to drop)
        best = max(short, key=lambda r: (short[r], w[r]))
        cur = self.choice.get(i)
        # [D] review s8t332: a rare role with no team shortfall (short < 0) is not kept by the margin - else the extra AT man keeps that kit
        if cur and cur[0] in short and not (cur[0] in rare_ and short[cur[0]] < 0) and short[cur[0]] >= short[best] - KEEP_MARGIN: best = cur[0]
        have = " ".join(f"{r}{cnt[r]}/{tgt_[r]:.1f}{' team' if r in rare_ else ''}" for r in ROLES if r in short)
        return best, self.kit_for(t, best, i, now), f"{'sq' + str(s['id']) if s else 'team'} {why}: {have}"

    def _seat_check(self, i, b, sc):
        """v59z111 test evidence: SEAT_CHECK_S after a bot spawned on a restricted kit - does it sit in a vehicle of that class?"""
        cls, t0, nm = sc; v = None
        try:
            if b.get("veh") not in (None, "0x00000000", "0"): v = self.crew.vehicle_of_bot(i)
        except Exception: v = None
        ok = False
        if v is not None:
            if cls == "pilot":
                from .naval import CRAFT_VT
                ok = CRAFT_VT.get(v.get("vtype")) == "plane"
            else:
                ro = self.crew.role(v); nv = getattr(self.crew, "naval", None)
                ok = ro in CREW_VEH_ROLES or ro == "submarine" or bool(nv is not None and nv.is_ship(v))
        self.ctx.inc(f"kitsel_{cls}_{'seated' if ok else 'in_other' if v is not None else 'on_foot'}")
        if self.ctx.stats.get("kitsel_check_log", 0) < 60:
            self.ctx.inc("kitsel_check_log")
            self.ctx.log(f"KITCHECK bot{i} spawned on the {cls.upper()} kit {nm}: {SEAT_CHECK_S:.0f} s later " + (f"in {v.get('name')} ({'its class' if ok else 'NOT a vehicle of its class'})" if v is not None else "ON FOOT"))

    # ---------- tick ----------
    def tick(self, now):
        if (not self.kits and now - self._kt > KITS_ASK_S) or now - self._kt > KITS_REASK_S:
            self._kt = now; self.ctx.send("kits"); self.ctx.send(f"kitguard {1 if self.guard else 0}")   # v59z111: DLL v104n KITGUARD on / off (switch 'kitguard')
        if now - self._bkt >= BOTKITS_S: self._bkt = now; self.ctx.send("botkits")   # v59z112
        tq_ = self.__dict__.get("gtq")
        if now - self._gkt >= (GKITS_TILE_S if (tq_ is not None and tq_.mode == "tiles") else GKITS_S) and (self.gk_ask < GK_GIVEUP or self.gk_n > 0):   # v59z115; second review: never gives up once the DLL has answered (1 s tile polls + a hitch)
            self._gkt = now; self.gk_ask += 1; v_ = getattr(self.crew, "veh", None); c_ = getattr(v_, "centre", None) or (0.0, 0.0); r_ = getattr(v_, "radius", None) or 3000.0
            if tq_ is None and "gtq" not in self.__dict__:   # s8t339: the kit list on the same tiles rule as the vehicle list (switch vehtiles)
                self.gtq = None
                try:
                    from .tilequery import TileQuery as _TQ39
                    try:
                        from . import switches as _sw39; _on39 = _sw39.flag("vehtiles", True)
                    except Exception: _on39 = True
                    self.gtq = tq_ = _TQ39(self.ctx, "gkits", "K", 120, c_, r_, getattr(v_, "area", None), on=_on39, tag="KITQ", per_poll=8, poll_s=GKITS_TILE_S)
                except Exception as e_: self.ctx.log(f"KITQ tile query not loaded {e_!r}")
            if tq_ is not None:
                try:
                    w_ = self.__dict__.get("gk_watch") or {}
                    for o_ in [o_ for o_, q_ in w_.items() if q_[2] < now]: w_.pop(o_, None)
                    tq_.send(now, hot=[(q_[0], q_[1], 2.0, o_) for o_, q_ in w_.items()] or None)   # a pressed kit's tiles first (second review: its home tile too)
                    if now - self.__dict__.get("_tqlog", 0.0) >= 120.0: self._tqlog = now; self.ctx.log("KITQ " + tq_.summary() + f", kits known {len(self.gk)}")
                except Exception as e_: self.ctx.inc("kq_exc"); (self.ctx.stats.get("kq_exc", 0) <= 3) and self.ctx.log(f"KITQ send failed {e_!r}"); self.ctx.send(f"gkits {c_[0]:.1f} {c_[1]:.1f} {r_:.0f}")
            else: self.ctx.send(f"gkits {c_[0]:.1f} {c_[1]:.1f} {r_:.0f}")
            if self.gk_ask == GK_GIVEUP and self.gk_n == 0: self.ctx.log(f"KITGROUND the DLL does not answer 'gkits' ({GK_GIVEUP} requests) - older than v104p: no kit pick-up")
        dirty = self.ctx.__dict__.pop("spawn_plan_dirty", False)   # v59z111: spawnsel changed a spawn plan in this loop pass - the kits follow in the same pass
        if (now - self._st < SEL_EVERY_S and not dirty) or not self.kits: return
        self._st = now
        rows = [(i, b, False) for i, b in list(self.ctx.bots.items())]
        for i, rec in list((self.ctx.__dict__.get("spawn_absent") or {}).items()):   # v59z113: dead = no row for ABSENT_S..ABSENT_MAX_S (spawnsel v59z101)
            if i not in self.ctx.bots and ABSENT_S <= now - rec[2] <= ABSENT_MAX_S: rows.append((i, rec[1], True)); self.hits.team.setdefault(i, rec[0])
        for i, b, absent in rows:
            if b.get("kind") not in (1, 2) or person_row(i, b): continue   # s8t347: a human player picks their own kit - no ask, no probe, no kit learning
            t = self.hits.team.get(i)
            if t not in self.kits: continue
            if absent: self.ctx.inc("kitsel_absent_pick")
            if not absent and not self.health.dead(i):
                self.t_alive.setdefault(i, now); self._score(i, b, t, now)   # s8t490 KITSCORE
                a = self.asked.get(i); inv = (self.items.inv.get(i) or {}) if self.items else {}
                if self.bk_n and i in self.bk:
                    # v59z113: the DLL reports the kit this bot spawned with - what it carries is booked on THAT kit, once per life
                    if now - self.t_alive[i] > LEARN_AFTER_S and b.get("sol") and inv.get("sol") == b.get("sol") and self.life.get(i) != b.get("sol") and i not in self.picked:   # v59z115: not the items of a kit taken from the ground
                        r = self._items_role(i)
                        if r:
                            self.life[i] = b.get("sol"); k_ = self.bk[i]; key = (t, k_); nr = (self.kits.get(t) or {}).get(k_, ("?", None))
                            # FACT [V FH kit files]: 4German_OfficerMp40 = MP40 + Binoculars; binoculars alone made it a 'scout'. A kit
                            # the name calls assault stays assault unless it carries a weapon named sniper [D]
                            if r == "scout" and nr[1] == "assault" and not any("sniper" in (n_ or "").lower() for n_ in self.items.by_index(i).values()): r = "assault"
                            if a and a[3] != b.get("sol"):   # asked in an earlier life: did the game give it?
                                self.ctx.inc("kitsel_got_asked" if a[1] == k_ else "kitsel_got_other"); self.asked.pop(i, None); self.choice.pop(i, None)
                            if nr[1] in SPECIAL: self.spec[i] = (nr[1], now, nr[0]); self.ctx.inc("kitsel_spawned_" + nr[1])
                            else:
                                n_ = self.seen.get((key, r), 0) + 1; self.seen[(key, r)] = n_
                                top_ = max(self.seen.get((key, q), 0) for q in ROLES)
                                if self.learned.get(key, nr[1]) != r and n_ >= top_ and (nr[1] == r or n_ >= LEARN_N):   # the name already says it: nothing to learn, no line
                                    self.learned[key] = r; self.ctx.inc("kitsel_learn")
                                    self.ctx.log(f"KITSEL learned t{t} kit {k_} {nr[0]} = {r} (carried by {n_} of its spawns" + (f"; the name said {nr[1] or 'nothing'})" if nr[1] != r else ")"))
                    a = None   # the asked-kit learning below is for a DLL that does not report kits
                # spawned since the request (new soldier object, its item list read in this life - s8t78 sim: a stale list taught 'Assault = at')
                if a and now - self.t_alive[i] > LEARN_AFTER_S and b.get("sol") and b.get("sol") != a[3] and inv.get("sol") == b.get("sol"):
                    r = self._items_role(i)
                    if r:
                        self.asked.pop(i, None); self.choice.pop(i, None); key = (a[0], a[1])
                        nr = (self.kits.get(a[0]) or {}).get(a[1], ("?", None))
                        if nr[1] in SPECIAL or a[2] in SPECIAL:   # v59z111: a restricted kit is never learned by items; its seat is checked SEAT_CHECK_S later
                            if nr[1] in SPECIAL: self.spec[i] = (nr[1], now, nr[0]); self.ctx.inc("kitsel_spawned_" + nr[1])
                        else:
                            n_ = self.seen.get((key, r), 0) + 1; self.seen[(key, r)] = n_
                            if self.learned.get(key) != r and (nr[1] == r or n_ >= LEARN_N):   # a role against / without the name needs LEARN_N spawns (v59z111: 'without' too - the asked kit is not always the one the game gave)
                                self.learned[key] = r; self.ctx.inc("kitsel_learn")
                                self.ctx.log(f"KITSEL learned t{a[0]} kit {a[1]} {nr[0]} = {r}" + (f" (name said {nr[1] or 'nothing'}, {n_} spawns)" if nr[1] != r else ""))
                            self.ctx.inc("kitsel_spawned_" + ("ok" if r == a[2] else "other"))
                sc_ = self.spec.get(i)
                if sc_ and now - sc_[1] >= SEAT_CHECK_S: self.spec.pop(i, None); self._seat_check(i, b, sc_)
                # v59z45 (s8t85 FACTS: 19 kit preferences for 57 deaths, DLL KITPREF applied once - bots respawned ~2 s after dying, before the brain
                # saw the death): a LIVING bot gets a STANDING kit preference every STANDING_S, so the DLL holds a fresh one when the game respawns it
                cls_ = self.plan_class(i, now)[0]
                if now - self.stand.get(i, -1e9) >= STANDING_S + (i % 8) * 0.25 or cls_ != self.pcls.get(i):   # v59z111: a changed spawn plan (plane / crew seat <-> none) re-picks at once
                    self.stand[i] = now; self.pcls[i] = cls_; pk = self._pick(i, t, now)
                    if pk and pk[1] is not None and pk[1] >= 0:
                        role, k, why = pk
                        a2 = self.asked.get(i)   # a request still waiting to learn this life's spawn is kept; else this life's soldier is the reference
                        if a2 is None or (a2[3] == b.get("sol") and a2[1] != k) or (a2[3] != b.get("sol") and now - self.t_alive[i] > 30.0): self.asked[i] = (t, k, role, b.get("sol"))
                        sp = self.sent.get(i)
                        if not (sp and sp[0] == k and now - sp[1] < RESEND_S):
                            self.sent[i] = (k, now); self.ctx.send(f"kitpref {i} {k}"); self.ctx.inc("kitsel_standing")
                continue
            self.t_alive.pop(i, None); self.life.pop(i, None)
            if self.spec.pop(i, None) is not None: self.ctx.inc("kitsel_special_dead_before_check")
            pk = self._pick(i, t, now)
            if not pk or pk[1] is None: continue
            role, k, why = pk; prev = self.choice.get(i)
            if k < 0: self.choice.pop(i, None); self.asked.pop(i, None)   # plane job: the game's kit (clears an earlier preference in the DLL)
            else:
                if not prev or prev[0] != role: self.choice[i] = (role, k, now)
                self.asked[i] = (t, k, role, (self.asked.get(i) or (0, 0, 0, b.get("sol")))[3])   # sol = the dead soldier object
            sp = self.sent.get(i)
            if sp and sp[0] == k and now - sp[1] < RESEND_S: continue
            self.sent[i] = (k, now); self.ctx.send(f"kitpref {i} {k}"); self.ctx.inc("kitsel_pref"); self.ctx.inc("kitsel_" + role)
            if (not prev or prev[0] != role) and self.ctx.stats.get("kitsel_log", 0) < LOG_MAX:
                self.ctx.inc("kitsel_log"); nm = (self.kits.get(t) or {}).get(k, ("?",))[0]
                self.ctx.log(f"KITSEL bot{i} t{t} dead -> {role.upper()} (kit {k} {nm}) - {why}")
