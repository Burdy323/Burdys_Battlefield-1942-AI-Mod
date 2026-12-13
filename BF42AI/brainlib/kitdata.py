"""v59z112 KIT FACTS FROM THE MOD'S OWN FILES (USER 2026-11-16, Forgotten Hope: the Chutedisabler 'disables parachutes, so classes such as
riflemen or assault can't paradrop if that is being carried. hence, why it's important that a pilot kit flies a plane - so the bot can
parachute'). FACTS [V Mods/FH objects.rfa]: 658 files under objects/items hold the 665 'ObjectTemplate.create Kit <name>' templates, each
with 'ObjectTemplate.addTemplate <part / item>' lines; exactly ONE template in the mod has 'ObjectTemplate.OverrideAirMovementInhibitations 1'
- the ActiveKitPart Chutedisabler (objects/items/common/objects.con) - and every kit except the pilot and paratrooper ('P') kits adds it.
The base game has no template with that line [V Mods/bf1942 Objects.rfa: 41 kit files, 0 hits].
RULE [D from the user's statement]: a kit that adds a template carrying OverrideAirMovementInhibitations (not 0) has NO parachute.
load() reads every .con of the chain's object archives (FH: 5620 files in 1.3 s) once per archive signature and keeps the result in
BF42AI/kits_<mod>.json; kits a level ships inside its own archive are not read [U none known]."""
import os, sys, json
VER = 1


def parse(ents):
    """{entry name: bytes} -> ({kit template lower: {'name', 'items': [...], 'nochute': bool}}, [templates with the no-parachute line])"""
    kits = {}; flag = set()
    for _, b in ents.items():
        cur = None; kind = None
        for raw in b.decode("latin1", "replace").splitlines():
            p = raw.split()
            if len(p) < 2: continue
            c = p[0].lower()
            if c == "objecttemplate.create" and len(p) >= 3:
                kind = p[1].lower(); cur = p[2]
                if kind == "kit": kits[cur.lower()] = {"name": cur, "items": [], "nochute": False}
            elif c == "objecttemplate.active":
                cur = p[1]; kind = "kit" if cur.lower() in kits else None
            elif cur is None: continue
            elif c == "objecttemplate.addtemplate" and kind == "kit": kits[cur.lower()]["items"].append(p[1])
            elif c == "objecttemplate.overrideairmovementinhibitations" and p[1] != "0": flag.add(cur.lower())
    for k in kits.values(): k["nochute"] = any(x.lower() in flag for x in k["items"])
    return kits, sorted(flag)


def load(here, chain, log=print):
    """-> {kit template lower: {...}} for the running mod chain ({} when the archives cannot be read)"""
    t = os.path.join(here, "tools")
    if t not in sys.path: sys.path.insert(0, t)
    import gamefs
    if not chain: chain = gamefs.mod_chain(os.path.dirname(here), "bf1942")
    arcs = gamefs.object_archives(chain)
    if not arcs: return {}
    mod = os.path.basename(chain[0]); fp = os.path.join(here, f"kits_{mod}.json"); sg = gamefs.sig(arcs)
    try:
        d = json.load(open(fp))
        if d.get("ver") == VER and gamefs.sig_same(sg, d.get("sig")) and gamefs.sig_keys(sg) == gamefs.sig_keys(d.get("sig")): return d.get("kits") or {}   # s8t345 sigsize: a time-zone date shift is no change (gamefs.sig_same); review: the archive ORDER (mod priority) must match too
    except (OSError, ValueError): pass
    ents = {}
    for f in arcs:
        try: ents.update(gamefs.read_some(f, lambda n: n.endswith(".con")))
        except Exception as e_: log(f"KITDATA {os.path.basename(f)} unreadable {e_!r}")
    kits, flag = parse(ents)
    try: json.dump({"ver": VER, "sig": sg, "_source": f"brainlib/kitdata.py from {[os.path.basename(f) for f in arcs]}", "nochute_parts": flag, "kits": kits}, open(fp, "w"), indent=0, sort_keys=True)
    except OSError: pass
    log(f"KITDATA {mod}: {len(kits)} kit templates, {sum(1 for k in kits.values() if k['nochute'])} without a parachute (kit parts with OverrideAirMovementInhibitations: {flag or 'none'}) -> kits_{mod}.json")
    return kits
