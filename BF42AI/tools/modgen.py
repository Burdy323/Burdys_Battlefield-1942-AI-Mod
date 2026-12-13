"""v56 (USER 2026-11-02 stage 2: "generate vehicle, weapon and stationary-gun data automatically for any mod"). Game-wide data of one mod
chain, from the game folder only, with the same tools as the hand-built bf1942 files:
  vehicles_<mod>.json = tools/vehdata.build_game (vehicles, kit items, damage table in the game's run order) + tools/vehcrew (drive, seats,
    guns, entry points) + criticalDamage / hpLostWhileCriticalDamage (ObjectTemplate of the vehicle) + tools/armorfaces (armour per hull
    sector) + tools/vehsize (footprint);
  weapons_<mod>.json = tools/weapgen (every HandFireArms; checked: 242 of 242 values equal to the live-read bf1942 file); a template the
    base game's live-read weapons_bf1942.json also has keeps the live values the files do not set (devMod / fireDev / minDev defaults,
    heldFire) when the template's file values are the same as bf1942's;
  guns_<mod>.json = tools/guns.py (stationary guns, game part).
Objects = the chain's objects*.rfa (+ the base game's Game.rfa damage files through the chain's Game*.rfa). Work folder modwork/<mod>/;
modgen.json records the source archive signature (changed archives = rebuilt).
usage: python modgen.py <game root> <mod>"""
import sys, os, json, time, shutil, subprocess, traceback
TOOLS = os.path.dirname(os.path.abspath(__file__)); HERE = os.path.dirname(TOOLS); sys.path.insert(0, TOOLS)
import gamefs
GEN_VER = 13   # s8t434: 13 = aim_y / aim_p / ground_y / body_y (tools/hullaim.py) + sizes and armour of vehicles whose mesh file has another name than its template; s8t418: 12 = vehphys heli (helicopters: throttle engine + pitch/roll tilt bundle, no aileron) + vehdata tolerant ints (EoD crashed); s8t332: 11 = item projectile physics gm / bounce / coll / die_coll, reload / num_mag / cam_dof / ai_indirect / ai_thrown (vehdata) + altMelee only for a colliding, soldier-hurting AltFire child (weapgen: the FH Katana yell is not a stab); v59z142: 10 = weapons fireOnce (weapgen) + seat weapons minDev / fireDev / devMod (vehcrew); v59z130: 9 = weapons pellets / altMelee / thrown / _items and materialDamage from damage_system files (weapgen); v59z125: 8 = 'amphibious' (a Floater in the template tree, vehcrew); v59z123: 7 = a seat's pitch from the child bundle when the yaw bundle's pitch is 0/0 (vehcrew.seat_info: LVT4 / C47 / raft / XA42 Brownings, FH Gato AA); v59z113: 6 = FH random-geometry vehicles get their seats / entry points (vehcrew.walk); v56b: a new generator version rebuilds every mod's files once (v57: 3 = AT guns in guns_<mod>.json; v59: 4 = air / sea phys; v59z28: 5 = vehsize hull_y)

def main():
    root, mod = sys.argv[1:3]
    work = os.path.join(HERE, "modwork", mod); os.makedirs(work, exist_ok=True); logp = os.path.join(work, "modgen.log")
    def log(s):
        with open(logp, "a", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
    chain = gamefs.mod_chain(root, mod); objs = gamefs.object_archives(chain); games = gamefs.game_archives(chain); meshes = gamefs.mesh_archives(chain)
    sg = gamefs.sig(objs + games + meshes); stp = os.path.join(work, "modgen.json")
    try: st = json.load(open(stp))
    except (OSError, ValueError): st = {}
    outs = {k: os.path.join(HERE, f"{k}_{mod}.json") for k in ("vehicles", "weapons", "guns")}
    if st.get("gen") == GEN_VER and gamefs.sig_same(sg, st.get("sources"), objs + games + meshes, st.get("sources_crc")) and all(os.path.exists(p) for p in outs.values()):   # s8t345 sigsize: gamefs.sig_same
        log("up to date"); return 0
    sgc = gamefs.crc_map(objs + games + meshes)   # s8t345 review: the crc of the archives this run reads, taken before it reads them (next to sg)
    t0 = time.time(); log(f"MODGEN {mod}: chain {[os.path.basename(c) for c in chain]} objects {[os.path.basename(f) for f in objs]} game {[os.path.basename(f) for f in games]}")
    odir, gdir = os.path.join(work, "objects"), os.path.join(work, "game")
    shutil.rmtree(odir, ignore_errors=True); shutil.rmtree(gdir, ignore_errors=True)
    no = gamefs.extract(objs, odir, want=lambda n: n.endswith((".con", ".inc"))); ng = gamefs.extract(games, gdir, want=lambda n: n.endswith((".con", ".inc")))
    log(f"extracted {no} object files, {ng} game files")
    import vehdata, vehcrew, weapgen
    G = vehdata.build_game(odir, gdir); G["_source"] = f"tools/modgen.py (v56) vehdata.build_game from {[os.path.basename(f) for f in objs + games]}"
    tmpv = os.path.join(work, "vehicles.json"); json.dump(G, open(tmpv, "w"), indent=1, sort_keys=True)
    vehcrew.main(odir, tmpv)
    T, AI, W = vehdata.parse_templates(odir); J = json.load(open(tmpv)); nc = 0
    for key, v in J["vehicles"].items():   # burning: hp below criticalDamage loses hpLostWhileCriticalDamage per second (game data)
        pr = (T.get(key) or {}).get("props", {})
        if "criticaldamage" in pr: v["critical"] = vehdata.num(pr["criticaldamage"]); nc += 1
        if "hplostwhilecriticaldamage" in pr: v["crit_loss"] = vehdata.num(pr["hplostwhilecriticaldamage"])
    json.dump(J, open(tmpv, "w"), indent=1, sort_keys=True)
    env = dict(os.environ); env["PYTHONPATH"] = os.pathsep.join([TOOLS] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    land = None
    for dp, dn, fs in os.walk(odir):
        if os.path.basename(dp).lower() == "land" and os.path.basename(os.path.dirname(dp)).lower() == "vehicles": land = dp; break
    def run(args, name):
        with open(os.path.join(work, name + ".log"), "w") as lf: r = subprocess.call([sys.executable] + args, cwd=work, env=env, stdout=lf, stderr=subprocess.STDOUT)
        log(f"{name}: rc {r}"); return r == 0
    if land: run([os.path.join(TOOLS, "armorfaces.py"), land, ",".join(meshes), tmpv], "armorfaces")
    run([os.path.join(TOOLS, "vehsize.py"), odir, os.pathsep.join(meshes), tmpv], "vehsize")
    run([os.path.join(TOOLS, "vehphys.py"), odir, tmpv], "vehphys")   # v59: air / sea controls + physics (USER 2026-11-03: automatic per mod)
    J = json.load(open(tmpv))
    # weapons
    md = weapgen.material_damage(gdir); Wg = weapgen.build(T, vehdata.damage_table(gdir), md)
    try: live = json.load(open(os.path.join(HERE, "weapons_bf1942.json")))
    except (OSError, ValueError): live = {}
    for name, lv in live.items():
        if not isinstance(lv, dict): continue
        g = Wg.get(name)
        if g is None: Wg[name] = dict(lv, source="weapons_bf1942.json (live read; no file template in this mod)"); continue
        def _eq(a, b):   # v56b: numbers by value (the files say 2000, the live read 2000.0 - s7t22: K98Sniper lost its live minDev 0 -> crash)
            try: return abs(float(a) - float(b)) < 1e-6
            except (TypeError, ValueError): return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
        same = all(_eq(g.get(k), lv.get(k)) for k in ("magSize", "roundOfFire", "velocity", "material") if k in g and k in lv)
        if same:
            for k, x in lv.items():
                if k not in g: g[k] = x
    Wg["_source"] = f"tools/modgen.py (v56) tools/weapgen.py from the {mod} chain files; live-read bf1942 values added where the files are the same"
    # stationary guns (game part of guns.py; an empty level folder for its map part)
    empty = os.path.join(work, "nolevel"); os.makedirs(empty, exist_ok=True)
    run([os.path.join(TOOLS, "guns.py"), odir, empty, os.path.join(work, "guns.json"), os.path.join(work, "guns_map.json")], "guns")
    json.dump(J, open(outs["vehicles"], "w"), indent=1, sort_keys=True)
    json.dump(Wg, open(outs["weapons"], "w"), indent=1, sort_keys=True)
    if os.path.exists(os.path.join(work, "guns.json")): shutil.copy2(os.path.join(work, "guns.json"), outs["guns"])
    st = {"gen": GEN_VER, "sources": sg, "sources_crc": sgc, "mod": mod,   # s8t345: crc32 per archive (gamefs.sig_same)
 "chain": [os.path.basename(c) for c in chain], "vehicles": len(J.get("vehicles", {})), "items": len(J.get("items", {})),
          "weapons": len([k for k in Wg if not k.startswith("_")]), "critical": nc, "seconds": round(time.time() - t0)}
    json.dump(st, open(stp, "w"), indent=1)
    log(f"MODGEN {mod} done in {time.time() - t0:.0f} s: {st['vehicles']} vehicles, {st['weapons']} weapons -> {[os.path.basename(p) for p in outs.values()]}")
    return 0

if __name__ == "__main__":
    try: sys.exit(main())
    except Exception:
        try:
            with open(os.path.join(HERE, "modgen_crash.log"), "a") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
        except OSError: pass
        sys.exit(1)
