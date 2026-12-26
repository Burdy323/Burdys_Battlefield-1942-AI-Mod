"""objfiles.py (s8t441, USER 2026-12-14 'apply this to every aspect of the map generator') - the object templates (.con) of a map as ONE file instead of a folder of thousands.
FACTS [V Broodseinde, t441 ex.py]: reading all 6202 of them out of the archives takes 0.1 s, writing them as files 12 s, reading those back the first time up to 40 s (the virus scanner looks at each).
tools/mapbuild.py writes <work>/objects.pack; the readers (vehcrew, vehdata, guns, assetaudit, levelveh) go through walk() / open_() here, which take a real folder just as well (tools/modgen.py).
walk() gives the folders and files in the order os.walk gives them on this file system (by name in capitals) - with the same template twice the last one read wins."""
import os, io, pickle
_P = {}   # folder -> {folder: ([dirs], [files])}, {file: bytes}


def write(folder, entries):
    """entries = gamefs.read_entries(..) -> <folder>.pack; folder names that differ only in case are one folder (as gamefs.extract)"""
    seen = {}; L = []
    for _, (orig, b) in entries.items():
        parts = orig.split("/"); fixed = [seen.setdefault("/".join(x.lower() for x in parts[:k + 1]), parts[k]) for k in range(len(parts) - 1)]; L.append(("/".join(fixed + [parts[-1]]), b))
    with open(folder + ".pack.tmp", "wb") as f: pickle.dump(L, f, 4)
    os.replace(folder + ".pack.tmp", folder + ".pack"); _P.pop(os.path.normcase(os.path.abspath(folder)), None); return len(L)


def _get(folder):
    k = os.path.normcase(os.path.abspath(folder))
    if k not in _P:
        _P[k] = None
        if os.path.exists(folder + ".pack") and not os.path.isdir(folder):
            D, F = {"": ([], [])}, {}
            with open(folder + ".pack", "rb") as f: L = pickle.load(f)
            for rel, b in L:
                d, _, n = rel.rpartition("/")
                if d not in D:
                    p = ""
                    for x in d.split("/"):
                        q = p + "/" + x if p else x
                        if q not in D: D[q] = ([], []); D[p][0].append(x)
                        p = q
                D[d][1].append(n); F[os.path.normcase(os.path.join(os.path.abspath(folder), rel))] = b
            for a, b in D.values(): a.sort(key=str.upper); b.sort(key=str.upper)
            _P[k] = (D, F)
    return _P[k]


def isdir(folder): return bool(folder) and (os.path.isdir(folder) or os.path.exists(folder + ".pack"))


def walk(folder):
    """os.walk(folder)"""
    g = _get(folder)
    if g is None: yield from os.walk(folder); return
    st = [""]
    while st:
        d = st.pop(); a, b = (list(v) for v in g[0][d]); yield os.path.join(folder, *d.split("/")) if d else folder, a, b   # (the caller may sort / shorten the list of folders, as with os.walk)
        st += [d + "/" + x if d else x for x in reversed(a)]


def data(path):
    k = os.path.normcase(os.path.abspath(path))
    for g in _P.values():
        if g and k in g[1]: return g[1][k]
    with open(path, "rb") as f: return f.read()


def open_(path, encoding="latin1"): return io.TextIOWrapper(io.BytesIO(data(path)), encoding=encoding)
