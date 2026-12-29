"""v55 (USER 2026-11-02: map data must be generated automatically for every new map on every mod combination). The game's file system as the
map tools need it: the running mod's archive chain, a level's archives, and extraction. Pure Python (tools/rfa.py, tools/lzo.py).
FACTS [V on this PC 2026-11-02, Mods listing]: Mods/<mod>/Archives/*.rfa (objects.rfa, StandardMesh.rfa, StandardMesh_001.rfa ...),
Mods/<mod>/Archives/Bf1942/Game.rfa, Mods/<mod>/Archives/Bf1942/Levels/<Level>.rfa + <Level>_000/_001/_003.rfa patches (case varies:
'bf1942/levels' in the base mod, 'Bf1942/Levels' in XPack1). Mods/<mod>/init.con lists the mod's search paths ('game.addModPath Mods/X/')
[U exact lines - parsed at run time; first added = searched first [U]]; no addModPath -> [mod, bf1942].
Load order used here [D]: lowest-priority mod first, inside a mod the base archive before its patches (sorted names), a later file
overrides an earlier one with the same entry name."""
import os, re, glob
HERE = os.path.dirname(os.path.abspath(__file__))
import sys; sys.path.insert(0, HERE)
import rfa, lzo, struct
BAD_ENTRIES = []   # s8t418: (archive, entry) that read_entries could not unpack and skipped

def _ci(parent, name):
    """case-insensitive child of parent (None if missing)"""
    try:
        for n in os.listdir(parent):
            if n.lower() == name.lower(): return os.path.join(parent, n)
    except OSError: pass
    return None

def mod_chain(root, mod):
    """-> [mod dir, ...] highest priority first"""
    mods = _ci(root, "Mods"); out = []
    md = _ci(mods, mod) if mods else None
    ini = _ci(md, "init.con") if md else None
    if ini:
        for line in open(ini, encoding="latin1", errors="replace"):
            p = line.split()
            if len(p) >= 2 and p[0].lower() == "game.addmodpath":
                name = p[1].replace("\\", "/").strip("/").split("/")[-1]; d = _ci(mods, name)
                if d and d not in out: out.append(d)
    if md and md not in out: out.insert(0, md)
    base = _ci(mods, "bf1942") if mods else None
    if base and base not in out: out.append(base)
    return out

def _sorted_rfas(d):
    if not d: return []   # v55b: Windows glob ignores case - '*.rfa' and '*.RFA' returned every file twice (s7t21 cassino archives listed 2x)
    return sorted({os.path.normcase(os.path.abspath(p)): p for p in glob.glob(os.path.join(d, "*.rfa")) + glob.glob(os.path.join(d, "*.RFA"))}.values(), key=lambda p: os.path.basename(p).lower())

def _is_arc(f, stem):
    """v59z111 (FACT [V this PC, Mods/FH/Archives 2026-11-15]: objects.rfa, objects_modded.rfa (same size) and objects_original.rfa lie side by
    side; the old rule 'every file that starts with objects' read all three and let objects_original.rfa - a backup - override the archive in
    use (one entry differs: objects/handweapons/mas36grenade/objects.con). The base game's own patches are named <stem>_001.rfa
    [V Mods/bf1942/Archives: StandardMesh_001.rfa, sound_001.rfa, texture_001.rfa], the rule level_archives already uses): <stem>.rfa and
    <stem>_NNN.rfa only [U whether the game reads any other suffix]"""
    return re.fullmatch(re.escape(stem) + r"(_\d{3})?\.rfa", os.path.basename(f).lower()) is not None

def object_archives(chain):
    """objects.rfa + objects_NNN.rfa of the chain in load order (lowest priority first)"""
    out = []
    for md in reversed(chain):
        a = _ci(md, "Archives")
        out += [f for f in _sorted_rfas(a) if _is_arc(f, "objects")]
    return list(dict.fromkeys(out))

def mesh_archives(chain):
    out = []
    for md in reversed(chain):
        a = _ci(md, "Archives")
        out += [f for f in _sorted_rfas(a) if _is_arc(f, "standardmesh")]
    return list(dict.fromkeys(out))

def game_archives(chain):
    out = []
    for md in reversed(chain):
        a = _ci(md, "Archives"); b = _ci(a, "bf1942") if a else None
        out += [f for f in _sorted_rfas(b) if _is_arc(f, "game")]
    return out

def levels_dirs(chain):
    out = []
    for md in chain:
        a = _ci(md, "Archives"); b = _ci(a, "bf1942") if a else None; l = _ci(b, "levels") if b else None
        if l: out.append(l)
    return out

def level_archives(chain, level):
    """the level's archives in load order (lowest-priority mod first, inside a mod the base archive before its patches; a later file overrides).
    v59z111 (FACTS [V Mods/FH/Archives/bf1942/levels 2026-11-15]: Forgotten Hope ships El_Alamein.rfa (34 files), Market_Garden.rfa (20),
    Battle_Of_The_Bulge.rfa (41), Liberation_Of_Caen.rfa (68) and Midway.rfa (85) WITHOUT a Heightmap.raw - they change a base-game level and
    the rest of it comes from Mods/bf1942; the old rule returned the first mod's archives only, so such a level had no terrain to build
    from): every mod of the chain that has the level contributes [D: the game mounts the whole chain; U for a level a mod replaces whole -
    files only the lower mod has stay visible, as in the game]"""
    out = []
    for l in reversed(levels_dirs(chain)):
        out += [f for f in _sorted_rfas(l) if re.fullmatch(re.escape(level.lower()) + r"(_\d{3})?\.rfa", os.path.basename(f).lower())]
    return list(dict.fromkeys(out))

def all_levels(chain):
    """{level name: [archives in load order]} for every level visible to the chain (the highest-priority mod that has it wins)"""
    out = {}
    for l in levels_dirs(chain):
        grp = {}
        for f in _sorted_rfas(l):
            m = re.fullmatch(r"(.+?)(_\d{3})?\.rfa", os.path.basename(f), re.I)
            if m: grp.setdefault(m.group(1).lower(), []).append((m.group(2) is not None, f, m.group(1)))
        for k, v in grp.items():
            bases = [x for x in v if not x[0]]
            if not bases or any(k == o.lower() for o in out): continue
            out[bases[0][2]] = [x[1] for x in sorted(v, key=lambda x: (x[0], os.path.basename(x[1]).lower()))]
    return out

def strip_blockrem(b):
    """v59z88 (USER 2026-11-13: Market Garden's map data 'was not being built'. FACTS [V bf42brain.log 12:18:55 + the level archive]: the game had
    6 control points, 'LEVEL no level in the game folder matches the live control points', and the brain ran on the fallback level's (Tobruk)
    data. Market_Garden SinglePlayer/ControlPoints.con creates 9 points, 3 of them (OpenSpawnPoint_axisside_stnbrgbunker, AXIS_BASE,
    OpenSpawnPoint_alliedside_gettoblock) between the lines 'beginrem' and 'endrem' - the game's block comment; no reader here knew it, so the
    level index held 9 points and a level matches only with the same number): the bytes of a .con file with every line from a 'beginrem'
    line to its 'endrem' line emptied (the line count stays). Applied to every .con entry read from an archive (read_entries / extract /
    read_some), so the level index and every map tool see what the game runs."""
    if b"eginrem" not in b.lower(): return b
    nl = b"\r\n" if b"\r\n" in b else b"\n"; out = []; skip = False
    for ln in b.split(b"\n"):
        w = ln.strip().lower()
        if not skip and w.startswith(b"beginrem"): skip = True; out.append(b"\r" if nl == b"\r\n" else b""); continue
        if skip:
            if w.startswith(b"endrem"): skip = False
            out.append(b"\r" if nl == b"\r\n" else b""); continue
        out.append(ln)
    return b"\n".join(out)

# s8t513 MODEFILES. FACT [player report 2026-12-28, BattleGroup42]: on 21 of 160 levels StaticObjects.con holds no object, only 'if v_gpm == GPM_COOP / run SPStaticObjects.con / else / run
# MPStaticObjects.con'; on 5 levels Init/Terrain.con is such a switch and there are only HeightmapSP.raw / HeightmapMP.raw: no buildings or no ground in any map of ours. RULE (from the player's patch,
# checked and rewritten): such a file reads as what it runs in co-op, the heights its terrain names read as Heightmap.raw. Nothing more is read on other levels. MODE_LEVELS notes the switches met
MODE_LEVELS = []
MODE_VALUES = {"v_gm": "gmcoop", "v_gpm": "gpm_coop", "game.gamemode": "gmcoop", "game.gameplaymode": "gpm_coop"}
def coop_runs(txt):
    """the files a .con text runs in co-op (lowercase, with .con), in order"""
    st, out = [], []   # st: [this branch runs, a branch of this 'if' has run]
    for l in txt.splitlines():
        w = l.split(); k = w[0].lower() if w else ""
        if k in ("if", "elseif"):
            c = len(w) >= 4 and w[2] in ("==", "!=") and (MODE_VALUES.get(w[1].lower(), w[1].lower()) == w[3].lower()) == (w[2] == "==")
            if k == "if": st.append([c, c])
            elif st: st[-1] = [c and not st[-1][1], c or st[-1][1]]
        elif k == "else" and st: st[-1] = [not st[-1][1], True]
        elif k == "endif" and st: st.pop()
        elif k == "run" and len(w) > 1 and all(b[0] for b in st): r = w[1].replace("\\", "/").lower(); out.append(r if r.endswith(".con") else r + ".con")
    return out
def _mode_files(have, get, want):
    """{entry name: bytes} to read in place of the switches among the entries; have = {name: its bytes, None = not read}, get(name) -> bytes or None"""
    out = {}
    def text(n):
        """the bytes of a switch's files in co-op, None = no switch"""
        b = have.get(n); b = get(n) if b is None else b; t = (b or b"").decode("latin1").lower()
        if b is None or len(t) > 4000 or "object.create" in t or "geometrytemplate." in t: return None
        g = [q for q in (get(n.rsplit("/", 1)[0] + "/" + r) for r in coop_runs(t)) if q]
        return b"\r\n".join(g) if g else None
    for n in list(have):
        so = n.endswith("/staticobjects.con")
        if not so and not n.endswith("/init/terrain.con"): continue
        hm = n[:-len("init/terrain.con")] + "heightmap.raw"; hw = not so and hm not in have and (want is None or want(hm)); w_ = want is None or want(n)
        if not w_ and not hw: continue
        b = text(n)
        if b is not None and w_: out[n] = b; MODE_LEVELS.append(n)
        if hw:
            for l in (b if b is not None else have[n] if have[n] is not None else get(n) or b"").decode("latin1").splitlines():
                p = l.split()
                if len(p) > 1 and p[0].lower() == "geometrytemplate.file":
                    h = get(hm[:-len("heightmap.raw")] + p[1].replace("\\", "/").rsplit("/", 1)[-1].lower() + ".raw")
                    if h: out[hm] = h; MODE_LEVELS.append(hm); break
    return out

def read_entries(rfas, want=None):
    """{entry name (lowercase, '/'): (entry name as stored, bytes)} over the archives in order (later overrides); want(lowercase name) -> bool"""
    out = {}; where = {}
    for f in rfas:
        data = open(f, "rb").read()
        for e in rfa.entries(data):
            orig = e[0].replace("\\", "/"); n = orig.lower()
            if n.endswith((".con", ".raw")): where[n] = (f, e)
            if want is not None and not want(n): continue
            try: out[n] = (orig, lzo.read(data, e) if e[1] != e[2] else data[e[3]:e[3] + e[2]])
            except (IndexError, ValueError, struct.error): BAD_ENTRIES.append((os.path.basename(f), orig)); continue   # s8t418: one broken entry no longer ends a whole map build
            if n.endswith(".con"): out[n] = (orig, strip_blockrem(out[n][1]))   # v59z88
    def get(n):
        if n in out: return out[n][1]
        if n not in where: return None
        f, e = where[n]
        with open(f, "rb") as fh: fh.seek(e[3]); b = fh.read(e[2] if e[1] == e[2] else e[1] + 4096)
        try: b = b if e[1] == e[2] else lzo.read(b, (e[0], e[1], e[2], 0))
        except (IndexError, ValueError, struct.error): return None
        return strip_blockrem(b) if n.endswith(".con") else b
    for n, b in _mode_files({n: out[n][1] if n in out else None for n in where}, get, want).items(): out[n] = (out[n][0] if n in out else n, b)   # s8t513
    return out

def extract(rfas, dest, want=None):
    """write entries under dest keeping the stored names (a later archive's entry replaces an earlier one with the same name in any case);
    -> number of files"""
    ents = read_entries(rfas, want); n = 0; seen = {}   # folders merged ignoring case (patches spell 'Bf1942/Levels/berlin', the base 'bf1942/levels/Berlin')
    for _, (orig, b) in ents.items():
        parts = orig.split("/"); fixed = []
        for k_ in range(len(parts) - 1):
            low = "/".join(x.lower() for x in parts[:k_ + 1]); fixed.append(seen.setdefault(low, parts[k_]))
        p = os.path.join(dest, *(fixed + [parts[-1]])); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh: fh.write(b)
        n += 1
    return n

def find_ci(top, rel):
    """file under top whose path relative to top equals rel ignoring case (None if missing)"""
    rel = rel.replace("\\", "/").lower()
    for dp, _, fs in os.walk(top):
        for f in fs:
            if os.path.relpath(os.path.join(dp, f), top).replace("\\", "/").lower() == rel: return os.path.join(dp, f)
    return None

def sig(files):
    """[(name, size, mtime)] - a change in any source archive means the data must be rebuilt"""
    out = []
    for f in files:
        try: st = os.stat(f); out.append([os.path.basename(f), st.st_size, int(st.st_mtime)])
        except OSError: out.append([os.path.basename(f), None, None])
    return out

# s8t345 (switch sigsize; DISCUSS_WITH_BURD 2026-12-04 section 12.1: shipped map data counted as out of date on every other machine - Midway 32-133 s
# rebuild, Guadalcanal / Iwo Jima / Wake longer than a round, on the game's own AI meanwhile). FACT [V this PC 2026-12-05, scratchpad t345\stale_all.py]:
# 8 of the 16 built maps read stale ONLY by archive dates shifted +10800 / +25200 s (whole hours: time zone / local-time stamps), sizes equal (Anzio,
# Cassino, Hellendoorn, Mimoyecques, Iwo_Jima, Market_Garden, Omaha_Beach; Midway / GuadalCanal also by a changed _003 patch = real). Another system may
# give lower-case names (Linux) or copy dates. NOT name + size alone: tools/rfanew.py patch archives store literal-only LZO, so a re-made co-op patch
# with fixed-size pathmaps keeps its exact size. Rule (sig_covered / sig_same): same name (any case) and size, and the same date, or a date off by
# whole quarter hours up to 14 h (TZ_*), or the whole-file crc32 the build recorded (build.json / modgen.json 'sources_crc' {name lower: crc} - a
# separate key: tools/sim/run_sim.py unpacks each 'sources' entry as 3 values). Switch sigsize 0 = exact (name, size, date) as before. sig() unchanged.
TZ_STEP_S, TZ_MAX_S = 900, 14 * 3600   # [D]
def tz_shift(d):
    """a date difference a time-zone / summer-time / local-time stamp change makes: whole quarter hours, at most 14 h"""
    return d is not None and d != 0 and abs(d) <= TZ_MAX_S and d % TZ_STEP_S == 0

_CRC = {}
def file_crc(path):
    """crc32 of the whole file (1 MB reads), cached per (path, size, date) for the process; None when unreadable"""
    try: st = os.stat(path); k = (path, st.st_size, int(st.st_mtime))
    except OSError: return None
    if k not in _CRC:
        import zlib
        c = 0
        try:
            with open(path, "rb") as f:
                for b in iter(lambda: f.read(1 << 20), b""): c = zlib.crc32(b, c)
        except OSError: return None
        _CRC[k] = c
    return _CRC[k]

def _ck(name, size): return f"{str(name).lower()}|{size}"

def crc_map(files):
    """{'name lower|size': [crc32, ...]} - recorded by mapbuild / modgen next to 'sources' (review s8t345: a mod chain holds same-named archives -
    objects.rfa, standardmesh.rfa, FH's Midway.rfa over the base one - so a list per name + size, each file checked against it by its own path)"""
    out = {}
    for f in files:
        try: sz = os.path.getsize(f)
        except OSError: continue
        c = file_crc(f)
        if c is not None: out.setdefault(_ck(os.path.basename(f), sz), []).append(c)
    return out

def sig_covered(now, rec, paths=None, rec_crc=None):
    """every installed archive (now = sig(paths), same order) is one the data was built from (rec = recorded sig entries) - see the rule above.
    review s8t345: where the build recorded a crc for the name + size, the crc decides every date difference (a re-made same-size patch whose new
    date happens to be a whole quarter hour later is caught); the time-zone rule only for records without one"""
    if not sig_size_only(): return set(map(tuple, now or [])) <= set(map(tuple, rec or []))
    byk = {}
    for r in rec or []:
        if len(r) >= 2: byk.setdefault((str(r[0]).lower(), r[1]), []).append(r[2] if len(r) > 2 else None)
    pl = list(paths or []); rc = rec_crc if isinstance(rec_crc, dict) else {}
    for j, e in enumerate(now or []):
        k = (str(e[0]).lower(), e[1]); ds = byk.get(k)
        if ds is None: return False
        if any(d == e[2] for d in ds): continue
        cs = rc.get(_ck(*k))
        if cs:
            if j < len(pl) and file_crc(pl[j]) in cs: continue
            return False
        if any(d is not None and e[2] is not None and tz_shift(e[2] - d) for d in ds): continue
        return False
    return True

def sig_same(now, rec, paths=None, rec_crc=None):
    """the installed archives are exactly the recorded ones (sig_covered + nothing recorded is missing)"""
    return sig_covered(now, rec, paths, rec_crc) and set(sig_keys(rec)) <= set(sig_keys(now))

_SIGSIZE = None
def sig_size_only():
    global _SIGSIZE
    if _SIGSIZE is None:
        try:
            bf_ = os.path.dirname(HERE)
            if bf_ not in sys.path: sys.path.append(bf_)
            from brainlib import switches as _sw45; _SIGSIZE = _sw45.flag("sigsize", True)
        except Exception: _SIGSIZE = True
    return _SIGSIZE

# s8t370 SIG FILTER (server developer, for_burd/2_DETAIL.md question 3: their Conquest helper archive '<map>_005.rfa' holds only the bot set-up, yet
# made every shipped map stale on arrival; FACT [V Tobruk.rfa listing]: the level's bot set-up = AI.con + ai/conditions / prerequisites /
# StrategicAreas / Strategies.con, which no map tool reads - the tools read Pathfinding/*.raw and AIpathFinding.con, so those still count).
# An archive whose every entry is bot set-up (a file named AI.con, or one inside a folder named 'ai') or whose name the switch 'sigignore' lists
# (space-separated, any case, * wildcards) is left out of the map data's source list: not recorded by a build, not needed, not 'new'. Switch
# sigaionly 0 = the bot set-up rule off (the list still applies).
_SIGIGN = None
def _sig_ign_cfg():
    global _SIGIGN
    if _SIGIGN is None:
        ai_, pats_ = True, []
        try:
            bf_ = os.path.dirname(HERE)
            if bf_ not in sys.path: sys.path.append(bf_)
            from brainlib import switches as _sw70
            ai_ = _sw70.flag("sigaionly", True); pats_ = [p.lower() for p in (_sw70.raw("sigignore") or "").split() if p not in ("0", "-")]
        except Exception: pass
        _SIGIGN = (ai_, pats_)
    return _SIGIGN

def rfa_names(path):
    """entry names (lower case, '/') of an archive - directory only, no data read; None when unreadable"""
    import struct
    try:
        with open(path, "rb") as fh:
            o = struct.unpack("<I", fh.read(4))[0]; fh.seek(o); n = struct.unpack("<I", fh.read(4))[0]
            dd = fh.read(min(n * 300 + 64, 1 << 24)); p = 0; out = []
            for _ in range(n):
                L = struct.unpack_from("<I", dd, p)[0]; out.append(dd[p + 4:p + 4 + L].decode("latin1").replace("\\", "/").lower()); p += 4 + L + 24
        return out
    except (OSError, struct.error, ValueError): return None

def _entry_botsetup(n):
    parts = n.split("/")
    return parts[-1] == "ai.con" or "ai" in parts[:-1]

_IGN = {}
def sig_ignored(path):
    """-> why an archive does not count for map data ('listed' / 'bot set-up only'), else None"""
    import fnmatch
    ai_, pats_ = _sig_ign_cfg(); b = os.path.basename(path).lower()
    if any(fnmatch.fnmatchcase(b, p) for p in pats_): return "listed"
    if not ai_: return None
    try: st = os.stat(path); k = (path, st.st_size, int(st.st_mtime))
    except OSError: return None
    if k not in _IGN:
        ns = rfa_names(path); _IGN[k] = bool(ns) and all(_entry_botsetup(n) for n in ns)
    return "bot set-up only" if _IGN[k] else None

def sig_files(files):
    """the archives that count for map data (sig / crc_map / sig_covered input): files without the sig_ignored ones, order kept"""
    return [f for f in files if not sig_ignored(f)]

def sig_keys(s):
    """s8t345: which archives, in their order - [(name lower case, size)]; switch sigsize 0 -> [(name, size, date)]"""
    if not sig_size_only(): return [tuple(a) for a in (s or [])]
    return [(str(a[0]).lower(), a[1]) for a in (s or []) if len(a) >= 2]

def read_some(path, want):
    """{entry name (lowercase): bytes} for the entries want(name) accepts, reading only the directory and those entries (no full file read)"""
    import struct
    out = {}
    with open(path, "rb") as fh:
        o = struct.unpack("<I", fh.read(4))[0]; fh.seek(o); n = struct.unpack("<I", fh.read(4))[0]
        dd = fh.read(min(n * 300 + 64, 1 << 24)); p = 0; ents = []
        for _ in range(n):
            L = struct.unpack_from("<I", dd, p)[0]; name = dd[p + 4:p + 4 + L].decode("latin1"); p += 4 + L
            cs, us, off = struct.unpack_from("<3I", dd, p); p += 24; ents.append((name, cs, us, off))
        def body(name, cs, us, off):
            fh.seek(off)
            if cs == us: return fh.read(us)
            blob = fh.read(cs + 4096)   # segment table + data (cs = compressed bytes incl. the table [U]; the margin covers either reading)
            return lzo.read(blob, (name, cs, us, 0))
        where = {e[0].replace("\\", "/").lower(): e for e in ents}
        for nl, e in where.items():
            if want(nl): out[nl] = body(*e)
        for nl in [k for k in out if k.endswith(".con")]: out[nl] = strip_blockrem(out[nl])   # v59z88
        def get(n):
            if n in out: return out[n]
            if n not in where: return None
            try: b = body(*where[n])
            except (IndexError, ValueError, struct.error): return None
            return strip_blockrem(b) if n.endswith(".con") else b
        out.update(_mode_files({n: out.get(n) for n in where if n.endswith((".con", ".raw"))}, get, want))   # s8t513
    return out

# s8t456: a lock file that dies with its process (an open file's byte 0 locked by the system) - tools/modgen.py holds it while it writes, the brain asks
def lock_take(path, wait=0.0):
    """-> the open file that holds the lock (keep it; closing it or the end of the process gives it back), None when another process holds it"""
    import time
    t0 = time.time()
    while True:
        try: f = open(path, "a+b")
        except OSError: return None
        try:
            if os.name == "nt": import msvcrt; f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else: import fcntl; fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError: f.close()
        if time.time() - t0 >= wait: return None
        time.sleep(0.1)

def lock_held(path):
    if not os.path.exists(path): return False
    f = lock_take(path)
    if f is None: return True
    f.close(); return False
