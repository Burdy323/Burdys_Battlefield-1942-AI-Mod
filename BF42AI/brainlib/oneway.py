"""s8t510 ONEWAY (switch oneway): a building passage men get through in one direction only.
FACT [V Broodseinde, link 64 (993,740) -> (989,736)]: its far node lies 1.1 m over the trench floor. Down it goes (19 men in 11 rounds, none up); the man who wants back up stands at the step
and pushes. One man in every second round: bot21 w567, bot60 w568, bot33 w569, bot27 w572 (9 minutes, 42 building walks given up). The link stayed in use because others kept
'getting through' - the other way (LINK_OK_S). RULE [D]: who got through counts for his direction only. FAIL_N failures at the start within FAIL_S and nobody through from that side this
round -> closed from that side for the round, with every other passage that begins with the same step (same cell, same node); the other direction stays. Not when he would have no way left
at all, not for breakable doors, not by one man where earlier rounds got through. Maps/<level>/oneway.json {"from x,z,to x,z": [rounds closed, rounds somebody got through, starts since the last try]}:
closed at the start after LEARN_N rounds with nobody through; every TRY_N-th start it is tried again.
A closed side is a negative number in nav.link_bad (code): all tables and descents read it there."""
import json, math, os
try:
    try: from brainlib import switches as _sw
    except ImportError: import switches as _sw
    ON = _sw.flag("oneway", True)
except Exception: ON = True

FAIL_N, FAIL_S, NEAR_M, MEN_N = 3, 180.0, 3.5, 3   # [D]
LEARN_N, TRY_N, KEEP_N = 2, 8, 200                 # [D]


def code(li, l, a):
    """the number in link_bad that closes link li (its row l) for whoever starts at cell a"""
    return -1 - 2 * li - (0 if a == l[0] else 1)


def side(nav, c):
    """code -> (link, cell he starts from, other cell) or None"""
    li, s = divmod(-1 - c, 2)
    if c >= 0 or li >= len(nav.links): return None
    l = nav.links[li]; return li, l[s], l[1 - s]


def key(nav, a, b): return ",".join(str(v) for v in (nav.x0 + a % nav.w, nav.z0 + a // nav.w, nav.x0 + b % nav.w, nav.z0 + b // nav.w))


def _same(nav, li, a):
    """the links that begin with the same step as link li from cell a"""
    n = lambda l: l[3] if l[0] == a else l[4]
    L = nav.links; me = n(L[li]); return [li] + [q for _o, _c, q in nav.ladj.get(a, ()) if q != li and n(L[q]) == me]


def _st(nav): return nav.__dict__.setdefault("_oneway", {"ok": {}, "bad": {}, "T": {}, "shut": set(), "prior": set()})


def passed(nav, li, a, moved, now):
    """a man who started at cell a came out at the other end, moved = metres he covered"""
    if not ON or not 0 <= li < len(nav.links): return False
    l = nav.links[li]; b = l[1] if l[0] == a else l[0]
    if moved < 0.5 * math.hypot(a % nav.w - b % nav.w, a // nav.w - b // nav.w) or moved < 1.0: return False
    s = _st(nav); s["ok"][code(li, l, a)] = now; s["bad"].pop(code(li, l, a), None); return True


def failed(nav, li, a, i, x, z, now, reach=None, log=None):
    """man i who started at cell a gave up at (x, z) -> the links closed from that side now"""
    if not ON or not 0 <= li < len(nav.links) or li in nav.link_bad or li in (nav.__dict__.get("keep_links") or ()): return []
    if math.hypot(nav.x0 + a % nav.w + 0.5 - x, nav.z0 + a // nav.w + 0.5 - z) > NEAR_M: return []
    l = nav.links[li]; b = l[1] if l[0] == a else l[0]; c = code(li, l, a); s = _st(nav)
    if c in s["ok"] or c in nav.link_bad or math.hypot(a % nav.w - b % nav.w, a // nav.w - b // nav.w) <= NEAR_M: return []
    r = s["bad"][c] = [q for q in s["bad"].get(c, ()) if now - q[0] < FAIL_S] + [(now, i)]
    if len(r) < FAIL_N or ((s["T"].get(key(nav, a, b)) or (0, 0))[1] and len({q[1] for q in r}) < MEN_N): return []
    new = [q for q in _same(nav, li, a) if q not in nav.link_bad and code(q, nav.links[q], a) not in s["ok"]]; C = {code(q, nav.links[q], a) for q in new}
    s["bad"].pop(c, None)
    if reach is not None and not reach(nav, a, bad=nav.link_bad | C):
        if log: log(f"ONEWAY link {li} from ({nav.x0 + a % nav.w},{nav.z0 + a // nav.w}): nobody gets through, but it is the only way out - stays")
        return []
    nav.link_bad |= C; s["shut"] |= C
    if log: log(f"ONEWAY link {li} closed from ({nav.x0 + a % nav.w},{nav.z0 + a // nav.w}) (the other direction stays): {len(r)} failures at its start in {FAIL_S:.0f} s, nobody through from there; {len(new)} passages begin with this step")
    return new


def _path(nav, lvl=None): return os.path.join(lvl or os.path.dirname(os.path.abspath(nav.path)), "oneway.json")


def at_start(nav, lvl, log):
    """closed sides of earlier rounds -> number (before the tables are made)"""
    if not ON or not nav.links: return 0
    try: T = json.load(open(_path(nav, lvl)))["sides"]
    except (OSError, ValueError, KeyError, TypeError): return 0
    s = _st(nav); s["T"] = T; at = {}; n = 0
    for li, l in enumerate(nav.links): at.setdefault(key(nav, l[0], l[1]), []).append((li, l[0])); at.setdefault(key(nav, l[1], l[0]), []).append((li, l[1]))
    for k, v in T.items():
        if v[0] < LEARN_N or v[1]: continue
        v[2] += 1
        if v[2] >= TRY_N: v[2] = 0; continue
        for li, a in at.get(k, ()):
            if li not in nav.link_bad: c = code(li, nav.links[li], a); nav.link_bad.add(c); s["prior"].add(c); n += 1
    if n: log(f"ONEWAY {n} building passages are closed from one side (nobody got through that way in earlier rounds)")
    return n


def save(nav, log):
    """round's end -> number of sides known, None = nothing to write"""
    s = nav.__dict__.get("_oneway")
    if not ON or not s: return None
    T = s["T"]
    for c in s["shut"]:
        q = side(nav, c)
        if q: v = T.setdefault(key(nav, q[1], q[2]), [0, 0, 0]); v[0] += 1; v[2] = 0
    for c in s["ok"]:
        q = side(nav, c); v = T.get(key(nav, q[1], q[2])) if q else None
        if v: v[1] += 1
    if not T: return None
    for k in sorted(T, key=lambda k: T[k][0] - T[k][1])[:-KEEP_N]: T.pop(k)
    p = _path(nav); tmp = p + ".tmp"
    with open(tmp, "w") as f: json.dump({"sides": T, "note": "s8t510 oneway.py: from x,z,to x,z -> [rounds closed, rounds somebody got through, starts since the last try]"}, f, separators=(",", ":"))
    os.replace(tmp, p); log(f"ONEWAY {len(s['shut'])} sides closed this round, {len(T)} known"); s["shut"] = set(); s["ok"] = {}; return len(T)
