"""s8t347 (USER 2026-12-05, step 5 of BF42AI_review_of_DISCUSS_WITH_BURD.md: 'make sure that the map data comes from the appropriate game mode (i.e. any
differences between Conquest and Coop such as the flags)'). The control points of EVERY game mode of a level, as one list.
FACTS [V session scratchpad cpdiff.py / modes.py over levels_index.json, 2026-12-05]: 239 levels; mode folders conquest 225, singleplayer (= co-op) 195,
tdm 76, ctf 54, objectivemode 11. 40 levels place their Conquest flags elsewhere than their co-op flags or have another number of them (built on this
PC: FH Battle_Of_Foy / Fall_Weiss-1939 / Iwo_Jima, XPack1 cassino, Battle_of_the_Bulge, Midway 2 vs 4, Omaha_Beach, Stalingrad, Wake); 37 have no co-op
folder at all. Every map build read SinglePlayer/ only: a Conquest round's other flags had no walking field and the brain ignored them (brainlib/cps.py
names a live flag after a known one within 3 m), and a level without a SinglePlayer folder could not be built (buildnav3 FileNotFoundError).
RULE: one list of the points of every mode folder that has a ControlPoints.con, each tagged with the modes that place it:
  - a point within MERGE_M (2D) of a point already listed is that flag (one entry; the first mode's name: singleplayer, conquest, then the rest);
  - another point keeps its name, '<name>_<mode>' when that name is taken by a point elsewhere;
  - per mode, the template that mode puts there (its own ControlPointTemplates.con: radius, team, unableToChangeTeam, onlyTakeableByTeam).
The brain keeps only the points the game reports (brainlib/level.py active_cps). Switch 'cpmodes' (0 = SinglePlayer/ only, as before).
  - s8t430 SLOWCP (USER 2026-12-12: 'I just generated the map "FH_Bombing_The_Reich-1943". However, the map generator got it wrong ... it's an
    objective map'). FACT [V its ControlPointTemplates.con, all 3 modes]: the two Allied airfield flags have NO unableToChangeTeam - the author wrote
    timeToGetControl 9999 + timeToLoseControl 9999 instead; they were marked capturable, so the round was played as a flag map. [V scan of the 560
    level archives on this PC]: 9 point templates have a time >= 600 s; they are bases (Bulge / Berlin ctf, Kbely / LD_Omaha tdm, these two) or neutral
    points that are kept for good once taken (LD_Omaha beach_base1 get 5 / lose 9999, Foy bridgebunker get 2 / lose 999 - these stay capturable).
    RULE: 'fixed' also when the control time is >= SLOW_CP_S, or a team owns the point at the start and the time to lose it is >= SLOW_CP_S.
    Switch slowcp.
  python cpmodes.py <level dir>      (prints the merged list)"""
import os, re, sys
MERGE_M = 3.0      # = brainlib/level.MATCH_M (a live point vs a file point)
SLOW_CP_S = 600.0  # [D] s8t430 SLOWCP: a point that takes this long to take / lose cannot be taken in a round (real flags: 1..120 s)
ORDER = ("singleplayer", "conquest", "objectivemode", "tdm", "ctf")

def _on():
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from brainlib import switches as _sw; return _sw.flag("cpmodes", True)
    except Exception: return True

def _slow_on():
    try:
        from brainlib import switches as _sw; return _sw.flag("slowcp", True)
    except Exception: return True

def _num(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v or ''); return float(m.group(0)) if m else 0.0

def _pos(s):
    try:
        from conpos import pos3   # v59z137 (tools/conpos.py): Mimoyecques '907.196/56.1322.616.016'
        return pos3(s)
    except ImportError:
        p = s.split('/')
        return tuple(_num(v) for v in p[:3]) if len(p) >= 3 else None

def mode_dirs(lvl):
    """{mode (lower case): folder} for every folder under the level that holds a ControlPoints.con, ORDER first"""
    out = {}
    for dp, _, fs in os.walk(lvl):
        if any(f.lower() == 'controlpoints.con' for f in fs): out.setdefault(os.path.basename(dp).lower(), dp)
    return {m: out[m] for m in sorted(out, key=lambda m: (ORDER.index(m) if m in ORDER else len(ORDER), m))}

def _file(d, name):
    for f in os.listdir(d):
        if f.lower() == name.lower(): return os.path.join(d, f)
    return None

def templates(path):
    """{template (lower case): {'radius', 'team', 'fixed', 'only'}} of a ControlPointTemplates.con (missing file -> {})"""
    out = {}; cur = None
    for line in ((path if hasattr(path, 'readline') else open(path, encoding='latin1')) if path else ()):   # s8t430: or an open text (mapbuild._slow_cps)
        p = line.split()
        if len(p) >= 3 and p[0].lower() == 'objecttemplate.create': cur = out.setdefault(p[2].lower(), {}) if p[1].lower() == 'controlpoint' else None
        elif len(p) >= 2 and cur is not None:
            k = p[0].lower()
            if k == 'objecttemplate.radius': cur['radius'] = _num(p[1])
            elif k == 'objecttemplate.team': cur['team'] = int(_num(p[1]))
            elif k == 'objecttemplate.unabletochangeteam': cur['fixed'] = int(_num(p[1])) == 1
            elif k == 'objecttemplate.onlytakeablebyteam': cur['only'] = int(_num(p[1]))   # v59z41 (Iwo sandBase_Cpoint: 2)
            elif k == 'objecttemplate.timetogetcontrol': cur['get'] = _num(p[1])
            elif k == 'objecttemplate.timetolosecontrol': cur['lose'] = _num(p[1])
    if _on() and _slow_on():   # s8t430 SLOWCP (rule in the module doc)
        for c in out.values():
            if slow(c): c['fixed'] = c['slow'] = True
    return out

def slow(c):
    """s8t430 SLOWCP: True when the template's control times keep the point with its first owner all round"""
    return c.get('get', 0.0) >= SLOW_CP_S or (c.get('team', 0) in (1, 2) and c.get('lose', 0.0) >= SLOW_CP_S)

def points(path):
    """[(name, (x, y, z))] of a ControlPoints.con (Object.create name = the template)"""
    out = []; cur = None
    for line in open(path, encoding='latin1'):
        p = line.split()
        if len(p) >= 2 and p[0].lower() == 'object.create': cur = p[1]
        elif len(p) >= 2 and p[0].lower() == 'object.absoluteposition' and cur:
            v3 = _pos(p[1])
            if v3: out.append((cur, tuple(float(v) for v in v3[:3])))
            cur = None
    return out

def read(lvl, modes=None):
    """-> {'cps': {name: [x, y, z]}, 'modes': {name: [mode, ...]}, 'tpl': {name: {mode: template}}, 'meta': {mode: templates()}, 'dirs': {mode: folder}}.
    modes: only these mode folders (None = every one; switch cpmodes 0 = singleplayer only, or the first mode when the level has none)"""
    dirs = mode_dirs(lvl)
    if modes is None and not _on(): modes = ('singleplayer',) if 'singleplayer' in dirs else tuple(dirs)[:1]
    if modes is not None: dirs = {m: d for m, d in dirs.items() if m in modes}
    cps, md, tp, meta = {}, {}, {}, {}
    for m, d in dirs.items():
        meta[m] = templates(_file(d, 'ControlPointTemplates.con'))
        for name, (x, y, z) in points(_file(d, 'ControlPoints.con')):
            hit = min((k for k, v in cps.items() if (v[0] - x) ** 2 + (v[2] - z) ** 2 <= MERGE_M ** 2),
                      key=lambda k: (cps[k][0] - x) ** 2 + (cps[k][2] - z) ** 2, default=None)
            if hit is not None and m in md[hit]: hit = None   # two points of one mode are two flags
            if hit is None:
                hit = name
                if hit in cps: hit = f'{name}_{m}'
                while hit in cps: hit += '_'
                cps[hit] = [round(x, 3), round(y, 3), round(z, 3)]; md[hit] = []; tp[hit] = {}
            md[hit].append(m); tp[hit][m] = name.lower()
    return {'cps': cps, 'modes': md, 'tpl': tp, 'meta': meta, 'dirs': dirs}

def info(r, name, mode=None):
    """template facts of a merged point: in this mode, else the first mode that has it -> {'radius', 'team', 'fixed', 'only'} (missing keys absent)"""
    ms = r['modes'].get(name) or []
    m = mode if mode in ms else (ms[0] if ms else None)
    return dict(r['meta'].get(m, {}).get(r['tpl'][name].get(m, ''), {})) if m else {}

if __name__ == '__main__':
    r = read(sys.argv[1])
    for n, p in r['cps'].items(): print(f"{n:32s} ({p[0]:.1f}, {p[2]:.1f}) {','.join(r['modes'][n]):40s} {info(r, n)}")
