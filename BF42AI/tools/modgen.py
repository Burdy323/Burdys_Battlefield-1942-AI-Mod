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
GEN_VER = 18   # s8t502 HOWITZER: 18 = seat pitch "base" (tools/vehcrew.base_pitch: the barrel's tilt on its mount - BF1918 heavy guns 10 deg up); s8t488: 17 = armour of every land driver, boat hulls (hull_box), turning circles (turn), AI plug-ins by the real link (ai_template), aircraft outlines, self-check (modcheck); s8t487: 16 = hull sizes without the wreck / far model (53 of 186 FH land drivers were too big); 15 = hull sizes of the vehicles with random geometries (FH gmc, opelblitz, bedford, zis5, the ...random tanks) and of land drivers listed as boats / planes (tools/vehsize.py); s8t468: 14 = seat pitch "mount" (tools/vehcrew.fire_mount: the barrel's turn on its pitch bundle); s8t434: 13 = aim_y / aim_p / ground_y / body_y (tools/hullaim.py) + sizes and armour of vehicles whose mesh file has another name than its template; s8t418: 12 = vehphys heli (helicopters: throttle engine + pitch/roll tilt bundle, no aileron) + vehdata tolerant ints (EoD crashed); s8t332: 11 = item projectile physics gm / bounce / coll / die_coll, reload / num_mag / cam_dof / ai_indirect / ai_thrown (vehdata) + altMelee only for a colliding, soldier-hurting AltFire child (weapgen: the FH Katana yell is not a stab); v59z142: 10 = weapons fireOnce (weapgen) + seat weapons minDev / fireDev / devMod (vehcrew); v59z130: 9 = weapons pellets / altMelee / thrown / _items and materialDamage from damage_system files (weapgen); v59z125: 8 = 'amphibious' (a Floater in the template tree, vehcrew); v59z123: 7 = a seat's pitch from the child bundle when the yaw bundle's pitch is 0/0 (vehcrew.seat_info: LVT4 / C47 / raft / XA42 Brownings, FH Gato AA); v59z113: 6 = FH random-geometry vehicles get their seats / entry points (vehcrew.walk); v56b: a new generator version rebuilds every mod's files once (v57: 3 = AT guns in guns_<mod>.json; v59: 4 = air / sea phys; v59z28: 5 = vehsize hull_y)

RC_BUSY = 3   # s8t456: another modgen of this mod is at work (the brain waits for that one)
def put(obj, path):
    """s8t456: written beside, then moved into place - a brain that starts meanwhile reads the old file or the new one, never half of one"""
    with open(path + ".tmp", "w") as f: json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(path + ".tmp", path)

def supply(mod, odir, log, anew=False):
    """s8t512 SUPPLYINDEX (facts at brainlib/supplyauto.py): supply_<mod>.json = the ammo / medic / repair depots of every object template; also for a mod whose data was made before this step"""
    p = os.path.join(HERE, f"supply_{mod}.json")
    if (os.path.exists(p) and not anew) or not os.path.isdir(odir): return
    try:
        import vehcrew; from supplymap_core import flat
        T, _ = vehcrew.parse(odir); o = {n: a for n, a in ((n, flat(T, n)) for n in T) if a}
        with open(p + ".tmp", "w") as f: json.dump(o, f, sort_keys=True)
        os.replace(p + ".tmp", p); log(f"supply index: {len(o)} templates with supply depots")
    except Exception as e: log(f"supply index failed {e!r}")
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
        supply(mod, os.path.join(work, "objects"), log)
        log("up to date"); return 0
    # s8t456 (USER 2026-12-17, FHSW on a slow PC: no vehicles_ / weapons_ / guns_FHSW.json): the brain no longer ends this program after 300 s - it goes on beside the game, so a
    # second start must not empty the work folder under it
    lk = gamefs.lock_take(os.path.join(work, "modgen.lock"), wait=2.0)
    if lk is None: log("another modgen of this mod is at work - exit"); return RC_BUSY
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
    supply(mod, odir, log, True)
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
    run([os.path.join(TOOLS, "armorfaces.py"), land or "-", ",".join(meshes), tmpv, odir], "armorfaces")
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
    if os.path.exists(os.path.join(work, "guns.json")): shutil.copy2(os.path.join(work, "guns.json"), outs["guns"] + ".tmp"); os.replace(outs["guns"] + ".tmp", outs["guns"])
    # s8t488: damage of the attack materials seat weapons carry that have no row in the damage table (0 = a dummy: deploy items, mine layers), and what no step could measure
    J["att_damage"] = {a: md.get(a) for a in sorted({str(w.get("att_direct")) for v in J["vehicles"].values() for s in v.get("seats") or [] for w in s.get("weapons") or []}) if a not in (J.get("damage") or {})}
    import modcheck
    try: est_ = modcheck.fill(J); log(f"estimated {len(est_)}: " + ", ".join(f"{k} {f} < {n}" for k, f, n in est_[:20]))
    except Exception as e_: log(f"modcheck.fill failed {e_!r}")
    put(Wg, outs["weapons"]); put(J, outs["vehicles"])
    af = os.path.join(work, "airframes.json")   # s8t488: aircraft outlines at every build, the live file replaced only when they changed (its time stamp is in every map's taxi signature)
    if run([os.path.join(TOOLS, "airframe.py"), mod, af], "airframe"):
        afl = os.path.join(HERE, f"airframes_{mod}.json")
        try: same_ = open(af, "rb").read() == open(afl, "rb").read()
        except OSError: same_ = False
        if not same_: shutil.copy2(af, afl + ".tmp"); os.replace(afl + ".tmp", afl); log("airframes changed")
    try: modcheck.report(HERE, mod, work, J, log)
    except Exception as e_: log(f"modcheck.report failed {e_!r}")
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
