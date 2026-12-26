"""s8t448 PYBUNDLE: make BF42AI\\python = Python's official Windows embeddable package (64-bit), so players need no Python install.

usage (from the BF42AI folder):  py tools\\pybundle.py [version] [--sha256 HEX] [--keep-zip]

USER 2026-12-15 ('Yes, bundle it', after a player asked for a built-in Python): the brain needs Python 3.14 64-bit because the numpy / scipy in
pylib are built for cp314; a player who installs whatever python.org offers (3.15 since October 2026) got a mismatch -> pip download. Steps:
  1. download https://www.python.org/ftp/python/<v>/python-<v>-embed-amd64.zip (HTTPS, python.org only);
  2. SHA-256 = the pinned value below, else --sha256, else the checksum printed on the python.org release page;
  3. every .exe / .dll / .pyd must carry a valid Authenticode signature of the Python Software Foundation or Microsoft;
  4. python3XX._pth: 'import site' switched on + sitecustomize.py (builds sys.path as a normal Python does: the started script's folder first
     [V s8t448 test: the embedded one leaves it out; the brain's tools import their neighbours that way], the current folder for -c / -m /
     stdin (s8t451), then PYTHONPATH (s8t450: the ._pth file makes it ignore PYTHONPATH - map-build steps lost numpy); -P / -I / -E as usual);
  5. smoke test (version, script folder, -c / -m current folder, PYTHONPATH, -P, numpy / scipy from pylib, a multiprocessing child), then BF42AI\\python.new -> BF42AI\\python; an older
     BF42AI\\python goes to DELETE\\python_<its version>.
The version's major.minor must equal pylib's cp tag. tools/makerelease.py ships the folder; the DLL (v106r) and server\\files\\setup.py start it
before any installed Python. Nothing outside the BF42AI folder is touched (no registry, no PATH)."""
import sys, os, re, glob, json, shutil, hashlib, zipfile, subprocess, time, urllib.request, argparse

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = "3.14.11"
PINNED = {"3.14.11": "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"}   # python.org release page, 2026-12-15
SIGNERS = ("Python Software Foundation", "Microsoft Corporation")
MARK = "BF42AI_python.txt"
SITECUSTOMIZE = '''"""BF42AI (tools/pybundle.py): sys.path as a normal Python install builds it. The embedded Python's ._pth file leaves out the started script's
folder (s8t448) and the current folder for -c / -m / stdin / the prompt (s8t451: 'python -m x' found no x in the current folder), and ignores
PYTHONPATH (s8t450: tools/mapbuild.py gives its steps numpy / scipy (BF42AI/pylib) that way; USER Tarawa 2026-12-16 01:27: vclear / worldnav /
wayout / shoregen 'No module named numpy'). The ._pth file also sets sys.flags.safe_path in every run, so -P is read from the command line
(sys.orig_argv); it sets sys.flags.isolated / ignore_environment as well, while the PYTHON* variables still act [V s8t451 test], so -I / -E
are read there too. As in a normal install: -P / -I / PYTHONSAFEPATH add no folder, -E / -I skip PYTHONPATH."""
import sys, os


def _bf42_path():
    a0 = sys.argv[0] if sys.argv else ""; oa = list(getattr(sys, "orig_argv", None) or [])[1:]
    cl = set(); k = 0
    while k < len(oa):   # the interpreter's own options, up to the script / -c / -m / -
        x = oa[k]
        if x == "-" or not x.startswith("-"): break
        if x.startswith("--"): k += 2 if x == "--check-hash-based-pycs" else 1; continue
        f = x[1:]; stop = False
        for j, ch in enumerate(f):
            if ch in "cm": stop = True; break
            if ch in "PIE": cl.add(ch)
            elif ch in "WX":
                if j == len(f) - 1: k += 1   # its value is the next argument
                break
        if stop: break
        k += 1
    noenv = bool(cl & {"I", "E"}); safe = bool(cl & {"P", "I"}) or bool(not noenv and os.environ.get("PYTHONSAFEPATH"))
    ent = None
    if not safe:
        if a0 in ("-c", ""): ent = ""   # -c / the prompt: '' (the current folder at import time)
        elif a0 in ("-m", "-"): ent = os.getcwd()
        elif os.path.isdir(a0) or (os.path.isfile(a0) and a0.lower().endswith((".pyz", ".pyzw", ".zip"))): ent = os.path.abspath(a0)
        elif os.path.isfile(a0): ent = os.path.dirname(os.path.abspath(a0))
    i = 0
    if ent is not None:
        if ent in sys.path: sys.path.remove(ent)
        sys.path.insert(0, ent); i = 1
    if not noenv:
        for p in [q for q in os.environ.get("PYTHONPATH", "").split(os.pathsep) if q]:
            if p not in sys.path: sys.path.insert(i, p); i += 1


try:
    _bf42_path()
except Exception:
    pass
del _bf42_path
'''


def pylib_tag():
    for p in glob.glob(os.path.join(HERE, "pylib", "numpy", "_core", "*.pyd")):
        m = re.search(r"\.cp(\d)(\d+)-win", p)
        if m: return int(m[1]), int(m[2])
    return None


def fetch(url, dst=None, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "BF42AI-pybundle"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if dst is None: return r.read().decode("utf-8", "replace")
        with open(dst, "wb") as f: shutil.copyfileobj(r, f)


def page_sha(v, name):
    t = fetch("https://www.python.org/downloads/release/python-%s/" % v.replace(".", "")).replace("\n", " ")
    i = t.find(name + ".sigstore")
    m = re.search(r'class="checksum">(.*?)</code>', t[i:i + 3000]) if i >= 0 else None
    h = re.sub(r"<[^>]*>|\s", "", m[1]).lower() if m else ""
    return h if re.fullmatch(r"[0-9a-f]{64}", h) else None


def signatures(folder):
    env = dict(os.environ, BF42_PYB_DIR=folder)
    ps = ("Get-ChildItem -LiteralPath $env:BF42_PYB_DIR -Recurse -File | Where-Object { @('.exe','.dll','.pyd') -contains $_.Extension.ToLower() } | ForEach-Object { "
          "$s = Get-AuthenticodeSignature -LiteralPath $_.FullName; $n = if ($s.SignerCertificate) { $s.SignerCertificate.Subject } else { '' }; "
          "'{0}|{1}|{2}' -f $_.Name, $s.Status, $n }")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, env=env, timeout=300)
    rows = [l.split("|", 2) for l in r.stdout.splitlines() if l.count("|") >= 2]
    bad = [x for x in rows if x[1] != "Valid" or not any(s in x[2] for s in SIGNERS)]
    return len(rows), bad


def run(py, args, cwd, env=None):
    r = subprocess.run([py] + args, capture_output=True, text=True, cwd=cwd, timeout=300, env=env)
    return r.returncode, (r.stdout + r.stderr).strip()


def smoke(folder):
    py = os.path.join(folder, "python.exe"); out = []
    rc, t = run(py, ["-c", "import sys,struct;print(sys.version.split()[0], struct.calcsize('P')*8)"], HERE); out.append(("version", rc, t))
    tdir = os.path.join(folder, "_bf42_selftest"); os.makedirs(tdir, exist_ok=True)
    with open(os.path.join(tdir, "pyb_neighbour.py"), "w") as f: f.write("OK = 1\n")
    with open(os.path.join(tdir, "pyb_main.py"), "w") as f: f.write("import sys, pyb_neighbour\nprint('argv0', sys.argv[0] != '', 'neighbour', pyb_neighbour.OK)\n")
    rc, t = run(py, ["-u", os.path.join(tdir, "pyb_main.py")], HERE); out.append(("script folder", rc, t))
    # s8t451: the rest of sys.path as a normal Python builds it (the ._pth file leaves it out; see SITECUSTOMIZE)
    rc, t = run(py, ["-c", "import pyb_neighbour; print('ok')"], tdir); out.append(("-c folder", rc, t))
    rc, t = run(py, ["-m", "pyb_neighbour"], tdir); out.append(("-m folder", rc, t or "ok"))
    env_ = dict(os.environ, PYTHONPATH=tdir); env_.pop("PYTHONSAFEPATH", None)
    rc, t = run(py, ["-c", "import sys, pyb_neighbour; print('ok', sys.path.index(%r))" % tdir], HERE, env_); out.append(("PYTHONPATH", rc, t))
    rc, t = run(py, ["-P", "-c", "import sys, os; sys.exit(0 if '' not in sys.path and os.getcwd() not in sys.path else 1)"], tdir); out.append(("-P", rc, t or "ok"))
    with open(os.path.join(tdir, "pyb_mp.py"), "w") as f: f.write("import multiprocessing as mp, pyb_neighbour\ndef f(x): return x * pyb_neighbour.OK\n"
                                                          "if __name__ == '__main__':\n    with mp.get_context('spawn').Pool(2) as p: print('mp', sum(p.map(f, range(5))))\n")
    rc, t = run(py, [os.path.join(tdir, "pyb_mp.py")], HERE); out.append(("multiprocessing", rc, t))
    shutil.rmtree(tdir, ignore_errors=True)
    code = ("import sys,os;sys.path.append(os.path.join(%r,'pylib'));import numpy,scipy,scipy.sparse.csgraph,scipy.spatial,sqlite3,ctypes,socket,"
            "multiprocessing,zlib,json;print('numpy',numpy.__version__,'scipy',scipy.__version__)" % HERE)
    rc, t = run(py, ["-c", code], HERE); out.append(("pylib", rc, t))
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("version", nargs="?", default=DEFAULT); ap.add_argument("--sha256"); ap.add_argument("--keep-zip", action="store_true")
    a = ap.parse_args(); v = a.version
    tag = pylib_tag(); mm = tuple(int(x) for x in v.split(".")[:2])
    if tag and mm != tag: raise SystemExit("pylib is built for Python %d.%d, not %s - pick a %d.%d.x version" % (tag + (v,) + tag))
    name = "python-%s-embed-amd64.zip" % v; url = "https://www.python.org/ftp/python/%s/%s" % (v, name)
    want = (a.sha256 or PINNED.get(v) or page_sha(v, name) or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", want): raise SystemExit("no SHA-256 for %s (not pinned, none on the release page) - pass --sha256" % name)
    zp = os.path.join(HERE, name + ".part"); new = os.path.join(HERE, "python.new"); dst = os.path.join(HERE, "python")
    print("download", url); fetch(url, zp)
    h = hashlib.sha256(open(zp, "rb").read()).hexdigest()
    if h != want: os.remove(zp); raise SystemExit("SHA-256 mismatch: got %s, want %s - nothing changed" % (h, want))
    print("sha256 ok", h, os.path.getsize(zp), "bytes")
    if os.path.isdir(new): shutil.rmtree(new)
    with zipfile.ZipFile(zp) as z:
        for n in z.namelist():
            if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/"): raise SystemExit("unsafe name in the zip: " + n)
        z.extractall(new)
    n, bad = signatures(new)
    if not n or bad: shutil.rmtree(new); raise SystemExit("signature check failed (%d files): %s" % (n, bad[:5]))
    print("signatures ok:", n, "files")
    pth = glob.glob(os.path.join(new, "python3*._pth"))
    if len(pth) != 1: raise SystemExit("no single python3XX._pth in the package")
    lines = open(pth[0]).read().splitlines(); lines = ["import site" if l.strip() == "#import site" else l for l in lines]
    if "import site" not in lines: lines.append("import site")
    open(pth[0], "w").write("\n".join(lines) + "\n")
    open(os.path.join(new, "sitecustomize.py"), "w").write(SITECUSTOMIZE)
    res = smoke(new); ok = True
    for k, rc, t in res:
        print("smoke %-13s rc %d: %s" % (k, rc, t.replace("\n", " | ")[:300])); ok = ok and rc == 0
    ok = ok and res[0][2].startswith(v) and "neighbour 1" in res[1][2]
    if not ok: raise SystemExit("smoke test failed - python.new left for a look, BF42AI\\python unchanged")
    open(os.path.join(new, MARK), "w").write(
        "Python %s, Windows embeddable package (64-bit), from %s\nSHA-256 %s (checked), Authenticode: %d files signed by %s\n"
        "made by tools\\pybundle.py %s; changes: %s 'import site' on, sitecustomize.py added (script folder first on sys.path, then PYTHONPATH)\n"
        "Python's license: LICENSE.txt in this folder. Used by BF42AI.dll (autobrain) and server\\files\\setup.py before any installed Python.\n"
        % (v, url, h, n, " / ".join(SIGNERS), time.strftime("%Y-%m-%d %H:%M"), os.path.basename(pth[0])))
    if os.path.isdir(dst):
        old = "?"
        try: old = re.match(r"Python (\d+\.\d+\.\d+)", open(os.path.join(dst, MARK)).read())[1]
        except (OSError, TypeError): pass
        bk = os.path.join(HERE, "DELETE", "python_%s_%s" % (old, time.strftime("%Y%m%d_%H%M%S")))
        os.makedirs(os.path.dirname(bk), exist_ok=True); shutil.move(dst, bk); print("old python ->", bk)
    os.rename(new, dst)
    if not a.keep_zip: os.remove(zp)
    print("BF42AI\\python = Python", v)


if __name__ == "__main__":
    main()
