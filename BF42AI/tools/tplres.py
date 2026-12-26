import sys, collections, re
def fl(v):
    m = re.match(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', v); return float(m.group(0)) if m else 0.0   # v59z111: leading number only (FH '-5.384-', see tools/vehcrew.fl)
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import rfa, lzo, objrot
A = '/mnt/user-data/uploads/Battlefield 1942/Mods/bf1942/Archives/'
# v55: BF_OBJ_RFAS = archives with ObjectTemplate .con files in load order (os.pathsep-separated; tools/mapbuild.py: the mod chain's objects*.rfa
# + the level's own archives); default = the cloud copy of the base game's Objects.rfa
RFAS = [p for p in os.environ.get('BF_OBJ_RFAS', A + 'Objects.rfa').split(os.pathsep) if p]
# v59z232 CO-OP BRANCHES (USER 2026-12-02 FH Iwo Jima 21:21: 'Planes were crashing during takeoff. Most notably, on the allied carrier.').
# FACTS: [V FH game.rfa bf1942/game/is_coop.con, read by the r332 analysis] v_is_coop is True for GMSingle or GPM_COOP - every game BF42AI runs;
# [V FH objects.rfa objects/vehicles/sea/enterprise/geometries.con lines 6-11] 'if v_is_coop == True / GeometryTemplate.file Enterprise_hull_SP_M1 /
# else / ... Enterprise_hull_M1 / endIf' - this parser kept the LAST assignment (the Conquest hull) and read BOTH branches of every such block
# (Bunker_HillComplex: the Conquest Hellcat spawners next to the co-op Corsair / SBD ones); [V scratchpad w332 coopscan.py] 149 FH .con files hold
# 'if v_is_coop == True|False' blocks (226 blocks: addTemplate / setPosition / spawn counts, 2 geometry files), the base game's Objects.rfa none.
# RULE [D]: with BF_TPL_COOP=1 (opt-in; set by tools/navalgen.py only, so every other builder reads the files as before) 'if v_is_coop == True|False'
# / 'else' / 'endIf' are evaluated with v_is_coop = True - lines in a branch the game skips are skipped; any other 'if' condition is not evaluated
# and both of its branches are read as before [U whether other conditions matter for the files read here]
COOP = os.environ.get('BF_TPL_COOP') == '1'
_COOP_RE = re.compile(r'^v_is_coop\s*==\s*(\w+)$', re.I)
def _cond(cs, c, p):
    """v59z232: the condition stack of one .con file after an if / else / elseIf / endIf line (True / False = evaluated branch, None = not evaluated)"""
    if c == 'if':
        m = _COOP_RE.match(' '.join(p[1:])); w = m.group(1).lower() if m else None
        return cs + [True if w in ('true', '1') else (False if w in ('false', '0') else None)]
    if not cs: return cs   # a stray else / endIf: nothing open
    if c == 'else': return cs[:-1] + [None if cs[-1] is None else not cs[-1]]
    if c == 'elseif': return cs[:-1] + [None]   # [U] not evaluated: read as before
    return cs[:-1]
COND_SKIPPED = collections.Counter()   # v59z232: lines skipped per first word (navalgen prints it)
OT = {}; GT = {}; cur = None; curg = None; kinds = collections.Counter()
# s8t441 (USER 2026-12-14 'sharing building data between maps - apply this to every aspect of the map generator'): the table of the mod's own archives is the same for every map of the mod, and
# every step (and worker process) read it again from the archives. With BF_TPL_CACHE=<folder> (tools/mapbuild.py: mapwork/_shared) it is kept there, per list of archives (path, size, time): once for
# the mod's archives - shared by all its maps - and once with the level's own on top
def _ckey(n):
    import zlib
    return os.path.join(_CACHE, 'tpl_%08x.pkl' % zlib.crc32(repr((5, COOP, [(os.path.normcase(os.path.abspath(p)), os.path.getsize(p), int(os.path.getmtime(p))) for p in RFAS[:n]])).encode()))
def _cload(n):
    import pickle
    try:
        with open(_ckey(n), 'rb') as f: return pickle.load(f)
    except Exception: return None
def _csave(n):
    import pickle
    try:
        q = _ckey(n); t = q + '.%d' % os.getpid(); os.makedirs(_CACHE, exist_ok=True)
        with open(t, 'wb') as f: pickle.dump((OT, GT, cur, curg, kinds, COND_SKIPPED), f, 4)
        os.replace(t, q)
    except OSError: pass
_CACHE = os.environ.get('BF_TPL_CACHE') or ''; _done = 0; _base = sum(1 for p in RFAS if '/levels/' not in p.lower().replace('\\', '/')) if _CACHE else 0
for _n in ([len(RFAS), _base] if _CACHE and RFAS else []):
    _c = _cload(_n) if _n else None
    if _c: OT, GT, cur, curg, kinds, COND_SKIPPED = _c; _done = _n; break
for _i, _f in list(enumerate(RFAS))[_done:]:
  if _CACHE and _i == _base and _i: _csave(_i)
  d = open(_f, 'rb').read()
  for e in rfa.entries(d):
    if not e[0].lower().endswith('.con'): continue
    _cs = []
    for raw in (lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]).decode('latin1').replace('\r', '').split('\n'):
        p = raw.strip().split()
        if not p: continue
        c = p[0].lower()
        if COOP:
            if c in ('if', 'else', 'elseif', 'endif'): _cs = _cond(_cs, c, p); continue
            if False in _cs: COND_SKIPPED[c] += 1; continue
        if c == 'objecttemplate.create' and len(p) >= 3:
            cur = {'type': p[1], 'geom': None, 'kids': [], 'coll': None, 'file': e[0]}; OT[p[2].lower()] = cur; curg = None; kinds[p[1]] += 1
        elif c == 'objecttemplate.activesafe' and len(p) >= 3:
            cur = OT.get(p[2].lower())
        elif cur is not None and c == 'objecttemplate.geometry' and len(p) >= 2: cur['geom'] = p[1].lower()
        elif cur is not None and c == 'objecttemplate.addtemplate' and len(p) >= 2: cur['kids'].append([p[1].lower(), (0, 0, 0), (0, 0, 0)])
        elif cur is not None and c == 'objecttemplate.setposition' and len(p) >= 2 and cur['kids']: cur['kids'][-1][1] = tuple(fl(v) for v in p[1].split('/'))   # s8t456 BARELINE: a line with no value (FHSW writes a bare 'ObjectTemplate.setPosition') is skipped - it stopped survey + laddergen, so the map got no building interiors / cover spots / ladders
        elif cur is not None and c == 'objecttemplate.setrotation' and len(p) >= 2 and cur['kids']: cur['kids'][-1][2] = tuple(fl(v) for v in p[1].split('/'))
        # s8t498 COLLWORD. FACTS [V EoD objects/buildings/o_temple01-03 'ObjectTemplate.HasCollisionPhysics 1'; Irving server rounds 12-22: men and tanks stuck 40 times on a low wall at (1411-1416.5,1375.3) that no map of ours held]: the
        # game takes the word with and without 'set' (tools/vehdata.py, weapgen.py knew that); only 'set' was read here, and a building written the other way had no collision mesh in the walking / driving map, its rooms, the shots
        elif cur is not None and c in ('objecttemplate.sethascollisionphysics', 'objecttemplate.hascollisionphysics') and len(p) >= 2: cur['coll'] = p[1]
        elif cur is not None and c == 'objecttemplate.setgroup' and len(p) >= 2 and p[1].lstrip('-').isdigit(): cur['grp'] = int(p[1])   # s8t455: a SpawnPoint's spawn group
        elif cur is not None and c == 'objecttemplate.damagefromwater' and len(p) >= 2 and p[1].lstrip('-').isdigit(): cur['wdmg'] = int(p[1])   # s8t455: 0 = the water does the vehicle no harm
        elif cur is not None and c in ('objecttemplate.setmaxrotation', 'objecttemplate.setminrotation', 'objecttemplate.setmaxspeed', 'objecttemplate.setacceleration') and len(p) >= 2:   # s8t457 RAMPFULL:
            cur.setdefault('rot', {})[c.split('.', 1)[1][3:]] = tuple(fl(v) for v in (p[1].split('/') + ['0', '0'])[:3])   # a rotational bundle's limits / speed (yaw/pitch/roll, deg)
        elif cur is not None and c == 'objecttemplate.setinputtopitch' and len(p) >= 2: cur.setdefault('rot', {})['inp'] = p[1].lower()
        elif c == 'geometrytemplate.create' and len(p) >= 3: curg = {'type': p[1], 'file': None}; GT[p[2].lower()] = curg
        elif curg is not None and c == 'geometrytemplate.file' and len(p) >= 2: curg['file'] = p[1].replace('\\', '/').split('/')[-1].lower()
if _CACHE and _done < len(RFAS): _csave(len(RFAS))
INHERIT = os.environ.get('BF_COLL_INHERIT') == '1'   # v53 (Tobruk): off = the Stalingrad build rules unchanged
def meshes(name, depth=0, _pcoll=None):
    """-> list of (mesh file, offset, (yaw, pitch, roll), collision flag) for a template, every part's transform composed down the tree.
    v59z221 (USER 2026-12-01 'map generator ignores tilt - make sure that is no longer the case'): a part with an offset two or more levels down was
    marked 'NESTED' and left out by every user of this list - the furniture of houses (civiltable, eubed, eucloset, mililocker, stecrate, ladders:
    2009 objects of the 123 levels) with its own turns and tilts - and a part's offset was not turned by its parent's rotation"""
    t = OT.get(name.lower()) or OT.get(name.lower() + '1'); out = []   # v59z113: FH setRandomGeometries - 'lodopelblitz' = lodopelblitz1 / 2 (see tools/vehcrew.walk)
    if t is None or depth > 4: return out
    co_t = t['coll'] if (t['coll'] is not None or not INHERIT) else _pcoll   # v53 [U]: BF_COLL_INHERIT=1 -> a template without its own
    #   hasCollisionPhysics takes the nearest ancestor's (Tobruk bunker1_M1 = Bundle with collision 1 > LodObject > bundle bunker1Interior (geometry))
    if t['geom'] and t['geom'] in GT and GT[t['geom']]['type'].lower() == 'standardmesh': out.append((GT[t['geom']]['file'], (0, 0, 0), (0, 0, 0), co_t))
    kids = t['kids'][:1] if (INHERIT and t['type'].lower() == 'lodobject') else t['kids']   # v53 [U]: LodObject -> only the first (near / interior) child
    for k, pos, rot in kids:
        pos = (tuple(pos) + (0, 0, 0))[:3]; rot = (tuple(rot) + (0, 0, 0))[:3]; R = objrot.mat(*rot) if rot != (0, 0, 0) else None
        for f, p2, r2, co in meshes(k, depth + 1, co_t):
            off = pos if p2 == (0, 0, 0) else objrot.add(pos, objrot.app(R, p2) if R is not None else p2)
            ro_ = rot if r2 == (0, 0, 0) else (r2 if R is None else objrot.euler(objrot.mul(R, objrot.mat(*r2))))
            out.append((f, off, ro_, co))
    return out
if __name__ == '__main__':
    print('templates', len(OT), kinds.most_common(8))
    names = [l.split()[1] for l in open(sys.argv[1], encoding='latin1') if l.startswith('Object.create')]
    for n in sorted(set(names), key=str.lower):
        t = OT.get(n.lower()); print(n, t and t['type'], t and t['coll'], meshes(n))
