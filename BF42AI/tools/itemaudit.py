"""s8t332 ITEM AUDIT (USER 2026-12-02: 'check to make sure that the bots know how to use equipment in Forgotten Hope (and subsequently, any other mod
that adds custom weapons/accessories) - such as the Rifle Grenades and AT Rifle Grenades').
Usage: python -B tools/itemaudit.py <mod> [--base DIR] [--build] [--quiet]
  <mod>    bf1942 / XPack1 / XPack2 / FH / ... (reads kits_<mod>.json, vehicles_<mod>.json, weapons_<mod>.json from the base folder)
  --base   the BF42AI folder holding those files (default: the parent of this tools folder when it has kits_<mod>.json, else the current folder)
  --build  item data built now from <base>/modwork/<mod>/objects + game by tools/vehdata.py (gen 11 keys: gm, bounce, reload ...) instead of
           the 'items' of vehicles_<mod>.json (a file made before modgen GEN_VER 11 lacks them: the classifier then uses its gen-10 fallbacks)
  --quiet  only the failures and the summary
Every kit item goes through the brain's own classifier (brainlib/itemuse.py) and the brain's own grenade choice (brainlib/grenade.py pick); per item
it prints the class, the range window of a grenade-class item, flags and WHO USES IT. It FAILS (exit 1) on:
  NO USE          an item no brain code fires / uses, outside the support allowlist (support: binoculars, airstrike spotters, *Deploy; 'selfkill')
  SHADOWED        a grenade-class item of a kit the grenade choice never picks for any target (soldier, each vehicle armour) and distance
  UNREACHABLE     a grenade-class item whose minimum range (AI minRange) lies beyond its reach / maximum range
  AT-NAMED        a kit whose name says anti-tank (kitsel.role_of_name) that kitsel.role_of_items does not read as 'at'
Who uses what [V brain code 2026-12-03]: firearm -> fight / VFIGHT (weapons.best_firearm); melee -> weapons.melee_index; heal -> medic.py, repair ->
engineer.py (exact names MedPack / RepairPack, the game looks them up); detonator / remote charge -> engineer.want_exp (exact name 'ExpPack');
mine -> engineer.want_mine (exact name 'Landmine'); timed charge -> breach.charge_item (slot >= 4, radius >= 8, fuse <= 10 s, <= 10 m/s, no AI
maxRange, not charged); hand / AT grenade, AP / AT launcher -> grenade.py (soldiers when the splash hurts them, vehicles whose material it hurts
>= grenade.GREN_VEH_MIN_MOD); indirect (the knee mortar) -> none yet (no live calibration)."""
import json, os, sys, collections
TOOLS = os.path.dirname(os.path.abspath(__file__))
STAGE = os.path.dirname(TOOLS)
sys.path.insert(0, STAGE)
from brainlib import itemuse, weapons, vehicles, kitsel, grenade

SUPPORT_OK = ("support",)       # [D] items bots need not use (binoculars, spotter airstrikes, *Deploy, ammo packs)
D_GRID = [float(x) for x in range(2, 101, 2)]   # [D] distances (m) the grenade choice is asked at
PICK_MAX = 60                   # [D] launches per kit, target and distance before the simulation stops
grenade.GRENPICK_ON = True      # the audit checks the new choice whatever switches.txt says


class _Ctx:
    def __init__(self):
        self.stats = collections.Counter(); self.bots = {0: {"sol": 1, "kind": 2}}; self.plan = {}
    def inc(self, k, n=1): self.stats[k] += n
    def rn(self, k): return self.stats.get(k, 0)   # s8t335: core.Ctx.rn (per-round log caps)
    def log(self, s): pass
    def on(self, *a): pass
    def send(self, *a): pass


class _Items:
    def __init__(self): self.m = {}
    def by_index(self, i): return self.m
    def current_name(self, i): return None


def load(base, mod, build):
    kits = json.load(open(os.path.join(base, f"kits_{mod}.json")))["kits"]
    vd = json.load(open(os.path.join(base, f"vehicles_{mod}.json")))
    try: wd = json.load(open(os.path.join(base, f"weapons_{mod}.json")))
    except (OSError, ValueError): wd = {}
    src = f"vehicles_{mod}.json items"
    if build:
        sys.path.insert(0, TOOLS); sys.path.append(os.path.join(base, "tools"))   # vehdata from this tools folder, its helpers (pathmap ...) from the base's
        import vehdata
        od, gd = os.path.join(base, "modwork", mod, "objects"), os.path.join(base, "modwork", mod, "game")
        vd = dict(vd); vd["items"] = vehdata.build_game(od, gd)["items"]; src = f"built now from modwork/{mod} (tools/vehdata.py)"
    V = object.__new__(vehicles.Vehicles); V.data = vd
    W = object.__new__(weapons.Weapons); W.db = wd
    return kits, V, W, src


def uses(n, inf, V, W, iu):
    """-> (use text or None for NO USE, allowed)"""
    c = inf["cls"]; it = V.item(n) or {}
    if c == "firearm": return ("fight (best_firearm)" + (" + anti-armour (VFIGHT)" if inf.get("at") else ""), True)
    if c == "melee": return ("melee (melee_index)", True)
    if c == "heal": return ("medic (exact name)", True)
    if c == "repair": return ("engineer repairs (exact name)", True)
    if c == "detonator": return ("engineer ExpPack detonator (exact name)", True)
    if c == "remote_charge": return (("engineer want_exp (exact name)", True) if inf["name"] == "ExpPack" else (None, False))
    if c == "mine": return (("engineer want_mine (exact name)", True) if inf["name"] == "Landmine" else (None, False))
    if c == "timed_charge":
        ok = ((it.get("item_index") or 0) >= 4 and (it.get("radius") or 0) >= 8.0 and 0 < (it.get("ttl") or 99) <= 10.0
              and 0 < (it.get("velocity") or 99) <= 10.0 and not it.get("ai_max") and it.get("heat_dependent") is not True)
        return (("breach charge (breach.charge_item)", True) if ok else (None, False))
    if c in itemuse.GREN_CLASSES:
        tg = []
        if grenade.Grenades.inf_ok(inf): tg.append("soldiers")
        vh = sorted({v.get("str_type") or "?" for v in V.data.get("vehicles", {}).values() if (V.dmg(n, v) or 0.0) >= grenade.GREN_VEH_MIN_MOD})
        if vh: tg.append("vehicles " + "/".join(vh))
        return (("grenade.py at " + ", ".join(tg), True) if tg else (None, False))
    if c in SUPPORT_OK: return ("support (not used)", True)
    if c == "unknown" and inf.get("selfkill"): return ("none - explodes in the thrower's hand (selfkill, allowlisted)", True)
    if c == "unknown" and inf.get("variants"): return ("random pick: " + inf.get("why", ""), True)
    return (None, False)


def shadowed(names, V, W, iu):
    """grenade-class items of one kit the brain's choice never picks: every target type x distance, launches booked until all are spent"""
    ctx = _Ctx(); items = _Items(); g = grenade.Grenades(ctx, items, None, None, None)
    g.veh, g.weapons = V, W
    for k, n in enumerate(names): items.m[10 * ((iu.item_info(n) or {}).get("slot") or 0) + k] = n
    cs = g.cands(0)
    if len(cs) < 2: return set()
    reps = {}
    for v in V.data.get("vehicles", {}).values():
        if v.get("material") is None: continue
        key = (v.get("str_type"), tuple(round(V.dmg(c[2], v) or 0.0, 3) for c in cs))
        if any(x >= grenade.GREN_VEH_MIN_MOD for x in key[1]): reps.setdefault(key, v)
    picked = set()
    for tgt in [grenade.INF] + list(reps.values()):
        for d in D_GRID:
            g.used = {}
            for _ in range(PICK_MAX):
                c = g.pick(0, tgt, d, None, 1)
                if c is None or c[3] != "ok": break
                lo, hi = itemuse.window(c[2])
                if not (lo <= d <= hi): break
                if isinstance(tgt, dict) and (V.dmg(c[1], tgt) or 0.0) < grenade.GREN_VEH_MIN_MOD: break
                picked.add(c[1]); k3 = (0, 1, c[1]); g.used[k3] = g.used.get(k3, 0) + 1
    return {c[2] for c in cs} - picked


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if not args: print(__doc__); return 2
    mod = args[0]; build = "--build" in argv; quiet = "--quiet" in argv
    base = None
    if "--base" in argv:
        k = argv.index("--base"); base = argv[k + 1] if k + 1 < len(argv) else None
        args = [a for a in args if a != base]
    if base is None:
        base = STAGE if os.path.isfile(os.path.join(STAGE, f"kits_{mod}.json")) else os.getcwd()
    if not os.path.isfile(os.path.join(base, f"kits_{mod}.json")): print(f"no kits_{mod}.json in {base} (use --base DIR)"); return 2
    kits, V, W, src = load(base, mod, build)
    iu = itemuse.get(V, W)
    use_n = collections.Counter(); kit_of = collections.defaultdict(list)
    for kn, k in kits.items():
        for n in k.get("items") or ():
            if n: use_n[n] += 1; kit_of[n].append(k.get("name") or kn)
    fails = []; rows = []; cls_n = collections.Counter()
    names = sorted(use_n, key=lambda s: (s.lower(), s))
    done = set()
    for n in names:
        inf = iu.item_info(n)
        if not inf: continue
        todo = [(n, inf)]
        if inf.get("variants"): todo += [(x, iu.item_info(x)) for x in inf["variants"]]
        for nm, f in todo:
            if f is None or nm.lower() in done: continue
            done.add(nm.lower())
            if f["cls"] == "unknown" and not f["data"] and not f.get("variants"): continue   # a kit part (helmet, pack): no item data
            cls_n[f["cls"]] += 1
            u, ok = uses(nm, f, V, W, iu)
            w = ""
            if f["cls"] in itemuse.GREN_CLASSES:
                lo, hi = itemuse.window(f); w = f" window {lo:.1f}-{hi:.1f} m"
                if lo > hi: fails.append(f"UNREACHABLE {nm} ({f['cls']}): minimum range {lo:.1f} m beyond its maximum {hi:.1f} m (AI {f['ai_min']}-{f['ai_max']}, reach {f['reach']})")
            fl = [x for x, y in (("AT", f.get("at")), ("at-main", f.get("at_main")), ("AP", f.get("ap")), ("rolls", f.get("rolls")), ("selfkill", f.get("selfkill"))) if y]
            rows.append(f"{nm:30s} {f['cls']:13s} slot {str(f.get('slot')):4s} kits {use_n.get(nm, 0):4d} |{w} v {f.get('velocity')} fuse {f.get('fuse')} r {f.get('radius')} "
                        f"ammo {f.get('ammo')} gm {f.get('gm')}{'' if f.get('gm_known') else ' (gen-10 default)'} reload {f.get('reload')} [{' '.join(fl)}]\n      USE: {u or 'NO USE'} | {f.get('why')}")
            if not ok: fails.append(f"NO USE {nm} ({f['cls']}: {f.get('why')}) in {use_n.get(nm, 0)} kits, e.g. {', '.join(sorted(kit_of.get(nm, []))[:3])}")
    # shadowed grenade-class items, per distinct grenade-item set of the kits
    seen = {}
    for kn, k in kits.items():
        its = [n for n in (k.get("items") or ()) if n]
        key = tuple(n for n in its if (iu.item_info(n) or {}).get("cls") in itemuse.GREN_CLASSES)
        if len(key) < 2: continue
        if key not in seen: seen[key] = (shadowed(list(key), V, W, iu), [])
        seen[key][1].append(k.get("name") or kn)
    for key, (sh, ks) in seen.items():
        for n in sorted(sh): fails.append(f"SHADOWED {n} in {len(ks)} kits ({', '.join(sorted(ks)[:3])}): never picked next to {', '.join(x for x in key if x != n)}")
    # AT-named kits
    item_at = lambda n: W.anti_armour_item(n, V)
    changed = []
    for kn, k in sorted(kits.items()):
        nm = k.get("name") or kn; its = [n for n in (k.get("items") or ()) if n]
        if kitsel.special_of_name(nm): continue
        old = kitsel.role_of_items(its, W.anti_armour_name); new = kitsel.role_of_items(its, W.anti_armour_name, item_at)
        if old != new: changed.append(f"{nm}: {old} -> {new}")
        if kitsel.role_of_name(nm) == "at" and new != "at":
            fails.append(f"AT-NAMED {nm} read as {new}: items {', '.join(n for n in its if (iu.item_info(n) or {}).get('data') or W.db.get(n))}")
    print(f"ITEMAUDIT {mod}: {len(kits)} kits, item data {src} (generation {11 if any('gm' in (x or {}) for x in (V.data.get('items') or {}).values()) else 10}), base {base}")
    if not quiet:
        for r in rows: print(r)
        print(f"kit roles changed by itemuse ({len(changed)}):")
        for c in changed: print("  " + c)
    print("classes: " + ", ".join(f"{c} {n}" for c, n in sorted(cls_n.items())))
    for f in fails: print("FAIL " + f)
    print(f"ITEMAUDIT {mod}: {'PASS' if not fails else str(len(fails)) + ' FAIL'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
