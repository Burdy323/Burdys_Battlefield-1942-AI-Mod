"""s8t370 (server developer, for_burd/2_DETAIL.md question 3): shipped map data counted as out of date on any other PC - build.json records made
before s8t345 hold no 'sources_crc', so gamefs.sig_covered needs the archive DATES to match, and another PC's dates never do.
This tool adds the crc32 of every source archive to each Maps/<key>/build.json whose data is current on THIS PC (gamefs.sig_covered true with the
installed archives: same name + size + date / time-zone shift / recorded crc). A stale map is left alone (its data really is from other archives;
rebuild it). Run it before shipping map data:
    python tools/addcrc.py            (all maps)        python tools/addcrc.py Midway Wake     (only these keys)
The old build.json is kept as build.json.bak_addcrc (once)."""
import sys, os, json, shutil
TOOLS = os.path.dirname(os.path.abspath(__file__)); HERE = os.path.dirname(TOOLS); GAME = os.path.dirname(HERE)
sys.path[:0] = [TOOLS, HERE]
import gamefs

def main(keys):
    mdir = os.path.join(HERE, "Maps"); n_ok = n_skip = 0
    for key in sorted(keys or os.listdir(mdir)):
        bj = os.path.join(mdir, key, "build.json")
        try: st = json.load(open(bj))
        except (OSError, ValueError): continue
        mod, level = st.get("mod"), st.get("level")
        if not mod or not level or not st.get("sources"): print(f"{key}: no sources recorded - skipped"); n_skip += 1; continue
        chain = gamefs.mod_chain(GAME, mod); fs = gamefs.sig_files(gamefs.level_archives(chain, level) + gamefs.object_archives(chain) + gamefs.mesh_archives(chain))
        if not gamefs.sig_covered(gamefs.sig(fs), st["sources"], fs, st.get("sources_crc")):
            print(f"{key}: STALE on this PC (the installed archives are not the ones the data was built from) - not changed; rebuild it"); n_skip += 1; continue
        rec = {(str(r[0]).lower(), r[1]) for r in st["sources"] if len(r) >= 2}
        new = {k: v for k, v in gamefs.crc_map([f for f in fs if (os.path.basename(f).lower(), os.path.getsize(f)) in rec]).items()}
        old = st.get("sources_crc") or {}
        merged = {k: sorted(set(old.get(k, [])) | set(new.get(k, []))) for k in set(old) | set(new)}
        if merged == old: print(f"{key}: crc already complete ({len(old)})"); n_ok += 1; continue
        if not os.path.exists(bj + ".bak_addcrc"): shutil.copy2(bj, bj + ".bak_addcrc")
        st["sources_crc"] = merged; json.dump(st, open(bj, "w"), indent=1)
        print(f"{key}: sources_crc {len(old)} -> {len(merged)} archives"); n_ok += 1
    print(f"done: {n_ok} current, {n_skip} skipped"); return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
