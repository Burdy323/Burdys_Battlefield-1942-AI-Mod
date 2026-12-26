"""stepbench.py (s8t441) - one map-build step run again on the inputs a build with BF_BENCH=1 kept, its result compared byte for byte with what that build made.
usage: py -3.14 tools/stepbench.py <map key> <step> [--prof N] [--tools <other tools folder>] [--log] [--keep] [--script <other file in tools>]   (list: py -3.14 tools/stepbench.py <map key>)"""
import sys, os, json, time, shutil, subprocess, hashlib, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)


def main():
    key = sys.argv[1]; B = os.path.join(ROOT, "mapwork", key, "bench")
    if len(sys.argv) < 3:
        R = [(json.load(open(os.path.join(B, n, "time.json")))["s"], n) for n in os.listdir(B) if os.path.exists(os.path.join(B, n, "time.json"))]
        print("  ".join(f"{n} {s:.0f}s" for s, n in sorted(R, reverse=True))); return
    name = sys.argv[2]; b = os.path.join(B, name); C = json.load(open(os.path.join(b, "cmd.json"))); tools = sys.argv[sys.argv.index("--tools") + 1] if "--tools" in sys.argv else HERE
    top = os.path.join(ROOT, "mapwork", key, f"bench_run_{os.getpid()}"); tmp = os.path.join(top, key); os.makedirs(tmp)   # (the folder's name is the map's: steps find Maps/<key> by it)
    for f in os.listdir(os.path.join(b, "in")):
        q = os.path.join(b, "in", f)
        try: os.link(q, os.path.join(tmp, f)) if f.startswith(("graph.", "store.")) else shutil.copy2(q, os.path.join(tmp, f))
        except OSError: shutil.copy2(q, os.path.join(tmp, f))
    for f in os.listdir(C["work"]):   # files a step reads by name (guns.json ..)
        q = os.path.join(C["work"], f)
        if os.path.isfile(q) and f.endswith(".json") and not f.startswith("graph") and not os.path.exists(os.path.join(tmp, f)): shutil.copy2(q, os.path.join(tmp, f))
    W = os.path.normcase(C["work"]); sub = lambda a: "|".join(os.path.join(tmp, os.path.basename(p)) if os.path.normcase(os.path.dirname(os.path.abspath(p))) == W and not os.path.isdir(p) and (os.path.splitext(p)[1]) else p for p in a.split("|"))
    args = [C["args"][0]] + [sub(a) for a in C["args"][1:]]; env = dict(os.environ, **({"BF_WORKERS": "1"} if "--prof" in sys.argv else {}), PYTHONDONTWRITEBYTECODE="1", BF_TPL_CACHE=os.path.join(ROOT, "mapwork", "_shared"), PYTHONPATH=os.pathsep.join([os.path.join(ROOT, "pylib"), os.path.join(os.path.dirname(os.path.abspath(tools)), "brainlib"), os.path.abspath(tools)]), **{k: v for k, v in C["env"].items() if k not in os.environ and k not in ("BF_TPL_CACHE", "BF_WORKERS", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "BF_BENCH")})
    args[0] = sys.argv[sys.argv.index("--script") + 1] if "--script" in sys.argv else args[0]; cmd = [sys.executable] + (["-m", "cProfile", "-o", os.path.join(tmp, "prof")] if "--prof" in sys.argv else []) + [os.path.join(tools, args[0])] + args[1:]
    t0 = time.time(); r = subprocess.run(cmd, cwd=tmp, env=env, capture_output=True, text=True, errors="replace"); dt = time.time() - t0
    if r.returncode: print("FAILED", r.stderr[-1500:]); shutil.rmtree(top, ignore_errors=True); return
    def h(p):   # zlib-packed files: what is in them (a step may pack quicker)
        b_ = open(p, "rb").read()
        if b_[:1] == b"\x78":
            try: b_ = __import__("zlib").decompress(b_)
            except Exception: pass
        return hashlib.sha1(b_).hexdigest()
    ref = sys.argv[sys.argv.index("--with") + 1] if "--with" in sys.argv else os.path.join(b, "out"); bad = []   # --with <folder>: compared with a kept run (what lies in Maps/<key> today may not be what the recorded build had)
    for f in sorted(os.listdir(os.path.join(b, "out"))):
        n = os.path.join(tmp, f); ok = os.path.exists(n) and h(n) == h(os.path.join(ref, f)); bad.append(f"{f} {'same' if ok else 'DIFFERENT' if os.path.exists(n) else 'missing'}")
    print(f"{name}: {dt:.1f} s (recorded {json.load(open(os.path.join(b, 'time.json')))['s']} s) | " + ", ".join(bad))
    if "--prof" in sys.argv:
        import pstats, io
        s = io.StringIO(); pstats.Stats(os.path.join(tmp, "prof"), stream=s).sort_stats("tottime").print_stats(int(sys.argv[sys.argv.index("--prof") + 1]))
        for l in s.getvalue().splitlines()[7:]:
            if l.strip(): print(l.replace(ROOT, "")[:150])
    if "--log" in sys.argv: print(r.stdout[-3000:])
    if "--keep" in sys.argv: print("kept in", tmp)
    else: shutil.rmtree(top, ignore_errors=True)


if __name__ == "__main__": main()
