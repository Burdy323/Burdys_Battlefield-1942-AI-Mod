"""s8t501 NAVPACK: the walking-map files of the built maps, packed or unpacked (what and why: brainlib/navfile.py).
usage: python navfiles.py size   [map ...]     what each map folder takes and what is still unpacked (changes nothing)
       python navfiles.py pack   [map ...]     nav_<level>*.bin, fields_clean.bin, coarse_cache.pkl of Maps\\<map> and mapwork\\<map> -> packed
       python navfiles.py unpack [map ...]     back to the plain files (only for a brain older than v59z388, which cannot read packed maps)
       python navfiles.py check  [map ...]     every packed file is read in full and its checksum compared
Every file is written beside the old one, read back, compared byte for byte and only then swapped in, with its old date. Needs the game and the server closed."""
import sys, os, time, zlib, subprocess
import navio
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); MB = 1048576.0


def game_runs():
    try: t = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace").stdout.lower()
    except OSError: return []
    return sorted({l.split('"')[1] for l in t.splitlines() if l.startswith('"bf1942') or l.startswith('"bf42') or l.startswith('"bfvietnam')} - {"bf1942 options.exe"})
def busy(d):
    """a job that rewrites this folder's walking maps is at work"""
    now = time.time(); L = (("build.lock", 3 * 3600), ("navlearn_auto.lock", 1800), ("navwater_auto.lock", 1800), ("navslope_auto.lock", 1800))
    return [n for n, s in L if os.path.exists(os.path.join(d, n)) and now - os.path.getmtime(os.path.join(d, n)) < s]


def pickle_file(p, to_packed):
    """coarse_cache.pkl: the pickle with or without zlib around it (brainlib/nav.py _coarse_cache_load reads both)"""
    st = os.stat(p)
    with open(p, "rb") as f: b = f.read()
    z = b[:1] == b"\x78"
    if z == to_packed: return None
    raw = zlib.decompress(b) if z else b; out = zlib.compress(raw, 6) if to_packed else raw; tmp = p + ".pktmp"
    with open(tmp, "wb") as f: f.write(out)
    with open(tmp, "rb") as f: r = f.read()
    if (zlib.decompress(r) if to_packed else r) != raw: os.remove(tmp); raise ValueError(f"{p}: the converted copy does not read back the same")
    os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns)); os.replace(tmp, p); return st.st_size, len(out)


def files(d):
    try: L = sorted(os.listdir(d))
    except OSError: return []
    return [os.path.join(d, f) for f in L if navio.is_nav(f) or f in ("fields_clean.bin", "coarse_cache.pkl")]
def raw_file(p):
    if p.endswith(".pkl"):
        with open(p, "rb") as f: return f.read(1) != b"\x78"
    return not navio.packed(p)
def total(d): return sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(d) for f in fs)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("size", "pack", "unpack", "check"): print(__doc__); return 2
    what, want = sys.argv[1], {a.lower() for a in sys.argv[2:]}; t0 = time.time()
    if what in ("pack", "unpack"):
        g = game_runs()
        if g: print("close the game / the server first:", ", ".join(g)); return 1
    n = bad = 0; a = b = 0
    for top in ("Maps", "mapwork"):
        root = os.path.join(HERE, top)
        for key in sorted(os.listdir(root)) if os.path.isdir(root) else ():
            d = os.path.join(root, key)
            if not os.path.isdir(d) or key == "_shared" or (want and key.lower() not in want): continue
            fs = files(d)
            if what == "size":
                r = [p for p in fs if raw_file(p)]; s = total(d); a += s; print(f"{top}\\{key:32s} {s / MB:7.1f} MB" + (f"   {len(r)} files not packed ({sum(map(os.path.getsize, r)) / MB:.0f} MB)" if r else "")); continue
            if what != "check" and (busy(d) or busy(os.path.join(HERE, "Maps", key))): print(f"{top}\\{key}: a map job is running there - left alone"); bad += 1; continue
            s0 = sum(map(os.path.getsize, fs)); k = 0
            for p in fs:
                try:
                    if what == "check":
                        if raw_file(p): continue
                        if p.endswith(".pkl"):
                            with open(p, "rb") as f: zlib.decompress(f.read())
                        elif zlib.crc32(navio.read(p)) != navio.crc(p): raise ValueError("wrong checksum")
                        k += 1
                    elif (pickle_file(p, what == "pack") if p.endswith(".pkl") else navio.convert(p, what == "pack")): k += 1
                except (OSError, ValueError, zlib.error) as e: bad += 1; print(f"  {p}: {e!r} - left as it was")
            s1 = sum(map(os.path.getsize, fs)); n += k; a += s0; b += s1
            if k: print(f"{top}\\{key:32s} {k} files {'good' if what == 'check' else f'{s0 / MB:7.1f} -> {s1 / MB:6.1f} MB'}", flush=True)
    if what == "size": print(f"together {a / MB:.0f} MB")
    else: print(f"{n} files {'checked' if what == 'check' else what + 'ed'}, {bad} problems" + ("" if what == "check" else f", {a / MB:.0f} -> {b / MB:.0f} MB") + f" ({time.time() - t0:.0f} s)")
    return 1 if bad else 0


if __name__ == "__main__": sys.exit(main())
