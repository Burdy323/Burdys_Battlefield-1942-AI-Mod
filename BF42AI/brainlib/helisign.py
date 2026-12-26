"""s8t498 HELISIGN: which way a helicopter's controls work is read in the game files, not guessed in the air.
FACTS [V Irving server round 12-22 03:08, logs/BF42AIsrv_20261222_030853_r1.log.gz]: CH-47 sortie 4: the hover test of the flight computer (raw input for a moment, then the nose rate) was 'unclear' three times - the
14 m helicopter answers slower than a Huey - and the DLL took 'heli sign assumed +1' for the pitch. The true sign is -1 (the test had shown it: nose down 0.9, 3.1, 7.3 deg/s with raw +1): the nose went from 0 to
-78 deg in 5 s, crash. The sign was stored: all 5 flights of the round ended 8-14 s after the lift-off, every man aboard dead. The Mi-8A had the same wrong pair in learned_calib.json since its first flight.
The rotor rack in Objects.con tells it: pitch acceleration + -> sign -1, roll acceleration - -> +1, rudder acceleration + -> +1; the 12 types with learned signs (2-5 flights, EoD and FH) agree without exception.
RULE [D] (switch helisign): signs from the files first; then the type's own flights; a type with neither takes the signs MAJ_N other types share; else the test in the air as before. 0 = as before."""
import os, re
try:
    from . import switches as _sw
    HELISIGN_ON = _sw.flag("helisign", True)
except Exception: HELISIGN_ON = True
MAJ_N = 3   # [D]
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AXES = ("hroll", "hpitch", "hyaw")
_memo = {}


def _sgn(s, k):
    try: v = float(s.replace("\\", "/").split("/")[k])
    except (AttributeError, IndexError, ValueError): return 0
    return (v > 0) - (v < 0)


def parse(objects, physics=""):
    """text of Objects.con / Physics.con -> (roll, pitch, yaw) signs, 0 = not told"""
    r = p = y = 0
    for blk in re.split(r"(?im)^[ \t]*ObjectTemplate\.create[ \t]+", objects + "\n" + physics)[1:]:
        kv = {}
        for k, v in re.findall(r"(?im)^[ \t]*ObjectTemplate\.(\w+)[ \t]+(.*?)[ \t\r]*$", blk): kv.setdefault(k.lower(), []).append(v)
        g = lambda k: (kv.get(k) or [""])[0]
        kind, acc = blk.split(None, 1)[0].lower(), g("setacceleration") or g("setmaxspeed")
        if kind == "rotationalbundle" and any("hoverengine" in a.lower() for a in kv.get("addtemplate", ())):
            if g("setinputtopitch").lower() == "c_pipitch": p = -_sgn(acc, 1)
            if g("setinputtoroll").lower() == "c_piroll": r = -_sgn(acc, 2)
        elif kind == "wing" and g("setinputtopitch").lower() == "c_piyaw": y = _sgn(acc, 1)
    return (r, p, y)


def from_files(tpl):
    """the signs of helicopter tpl from the mod's unpacked files (BF42AI/modwork/<mod>/objects), once per type"""
    k = str(tpl).lower()
    if k in _memo: return _memo[k]
    out = (0, 0, 0)
    try:
        base = os.path.join(HERE, "modwork")
        for m in sorted(os.listdir(base)):
            d = os.path.join(base, m, "objects", "Objects", "Vehicles", "Air", k)
            if not re.fullmatch(r"[\w. -]+", k) or not os.path.isfile(os.path.join(d, "Objects.con")): continue
            t = []
            for f in ("Objects.con", "Physics.con"):
                q = os.path.join(d, f)
                if os.path.isfile(q):
                    with open(q, encoding="latin1") as h: t.append(h.read())
            out = parse(*t[:2])
            if any(out): break
    except OSError: pass
    _memo[k] = out; return out


def signs(cal, tpl):
    """crew.cal -> [roll, pitch, yaw] for helicopter tpl (0 = the flight computer tests it)"""
    out = []; ff = from_files(tpl) if HELISIGN_ON else (0, 0, 0)
    for ax, f in zip(AXES, ff):
        c = cal.get((tpl, ax)); own = int(c[0]) if c and c[1] >= 1 else 0
        if not HELISIGN_ON or (not f and own and c[1] >= 2): out.append(own); continue
        if f: out.append(f); continue
        oth = [int(v[0]) for k, v in cal.items() if isinstance(k, tuple) and len(k) == 2 and k[1] == ax and k[0] != tpl and v and v[1] >= 2 and v[0]]
        out.append(oth[0] if len(oth) >= MAJ_N and len(set(oth)) == 1 else own)
    return out
