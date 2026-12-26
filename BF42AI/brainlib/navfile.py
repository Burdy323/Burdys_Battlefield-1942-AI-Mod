"""s8t501 NAVPACK (USER 2026-12-22: 'is there any way to lower the size of the generated map files without compromising AI ability, so we can get the per map
size down from 100 megabytes/150 megabytes?', 'Build it'): the one place that reads and writes the walking-map files nav_<level>*.bin and the point-field
cache fields_clean.bin.
FACTS [V Maps/, 50 levels, 5.2 GB]: 4.4 GB are nav_<level>.bin and its three spares (_nolinks, _prelearn, _nolinks_prelearn), stored as they are in memory: a
grid byte per cell, then two 16-bit distance fields per control point. A field changes by a few units from cell to cell, so 'difference to the cell on
the left, low and high bytes apart, zlib' takes Essen from 57.0 to 1.3 MB, Crete from 118 to 4 MB; every byte comes back (45 of 45 maps), 0.05 s to read
on a typical map, 0.34 s on Crete.
FORMAT  b'BFNZ1', uint32 length of the JSON head {raw: size, crc: crc32 of the unpacked file, w, cells, s: [[kind, unpacked size, packed size], ...]}, the
sections one after the other. Kind 'z' = zlib; 'f' = one field, filtered as above, then zlib. The unpacked content is the old file, byte for byte.
RULES  Readers use opened(path) (a file object for old and packed files alike; a section is unpacked only when it is read, so a head or a grid costs next to
nothing), writers create(path). size() / crc() give the values of the UNPACKED content: signatures and cache keys made before the packing stay
valid. Each file stands alone (a spare kept as the difference to the main map would be lost at the next bake). Switch navpack 0 = new files are written
the old way (both kinds are always read). tools/navfiles.py packs / unpacks / checks whole folders."""
import os, sys, json, struct, zlib, builtins

MAGIC = b"BFNZ1"
LEVEL, LEVEL_CACHE = 6, 1   # [V 45 maps: level 6 packs in 0.75 s at most and gives 20-30 % less than 1]; caches are written at the start of a round
_np = None


def _numpy():
    global _np
    if _np is None:
        try: import numpy as n_
        except ImportError:
            sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pylib"))
            try: import numpy as n_
            except ImportError: n_ = False
        _np = n_
    return _np


def on():
    try:
        try: from . import switches
        except ImportError: import switches   # a map tool that has brainlib itself on its path
        return bool(switches.flag("navpack", True))
    except Exception: return True


def _filter(b, w):
    """one 16-bit field (little endian, rows of w cells) -> its differences to the left, all low bytes, then all high bytes"""
    np = _numpy()
    if np:
        f = np.frombuffer(b, "<u2").reshape(-1, w); d = f.copy(); d[:, 1:] -= f[:, :-1]; q = d.view(np.uint8).reshape(-1, 2)
        return q[:, 0].tobytes() + q[:, 1].tobytes()
    import array
    a = array.array("H"); a.frombytes(b); d = array.array("H", a)
    for k in range(len(a)):
        if k % w: d[k] = (a[k] - a[k - 1]) & 0xFFFF
    q = d.tobytes(); return q[0::2] + q[1::2]


def _unfilter(b, w):
    np = _numpy(); n = len(b) // 2
    if np:
        r = np.frombuffer(b, np.uint8); q = np.empty((n, 2), np.uint8); q[:, 0] = r[:n]; q[:, 1] = r[n:]
        return np.cumsum(q.view("<u2").reshape(-1, w), axis=1, dtype="<u2").tobytes()
    import array
    from itertools import accumulate
    q = bytearray(2 * n); q[0::2] = b[:n]; q[1::2] = b[n:]; d = array.array("H"); d.frombytes(bytes(q)); out = array.array("H")
    for z in range(0, n, w): out.extend([v & 0xFFFF for v in accumulate(d[z:z + w])])
    return out.tobytes()


def _layout(data, layout):
    """-> (row length, cells, offsets where the sections start) of a walking map (layout None) or of head + fields (layout (w, cells))"""
    n = struct.unpack_from("<I", data, 0)[0]; p = 4 + n
    if layout is None: m = json.loads(bytes(data[4:p])); w = int(m["w"]); sz = w * int(m["h"]); cut = [0, p, p + sz]
    else: w, sz = layout; cut = [0, p]
    if w <= 0 or sz <= 0 or sz % w or len(data) < cut[-1] or (len(data) - cut[-1]) % (2 * sz): raise ValueError("not a walking-map layout")
    return w, sz, cut


def pack(data, layout=None, level=LEVEL):
    """the file's bytes -> the packed file's bytes"""
    w, sz, cut = _layout(data, layout); S, B = [], []
    for a, b in zip(cut, cut[1:]): z = zlib.compress(data[a:b], level); S.append(["z", b - a, len(z)]); B.append(z)
    for p in range(cut[-1], len(data), 2 * sz): z = zlib.compress(_filter(data[p:p + 2 * sz], w), level); S.append(["f", 2 * sz, len(z)]); B.append(z)
    h = json.dumps({"raw": len(data), "crc": zlib.crc32(data), "w": w, "cells": sz, "s": S}).encode()
    return b"".join([MAGIC, struct.pack("<I", len(h)), h] + B)


class Reader:
    """a packed file read like the old one: read(n), read(), seek(pos), tell(); a section is unpacked when it is needed and kept until the next one"""
    def __init__(self, path):
        self.f = builtins.open(path, "rb")
        try:
            if self.f.read(len(MAGIC)) != MAGIC: raise ValueError(f"{path}: not a packed file")
            n = struct.unpack("<I", self.f.read(4))[0]; self.head = json.loads(self.f.read(n)); self.sect = []; a, q = 0, len(MAGIC) + 4 + n
            for kind, r, z in self.head["s"]: self.sect.append((a, r, q, z, kind)); a += r; q += z
            if a != self.head["raw"]: raise ValueError(f"{path}: sections do not add up")
        except (struct.error, KeyError, TypeError) as e: self.f.close(); raise ValueError(f"{path}: damaged ({e!r})")
        except BaseException: self.f.close(); raise
        self.size = a; self.pos = 0; self._k = self._b = None

    def _section(self, k):
        if self._k != k:
            a, r, q, z, kind = self.sect[k]; self._k = self._b = None; self.f.seek(q)
            try: b = zlib.decompress(self.f.read(z))
            except zlib.error as e: raise ValueError(f"{self.f.name}: damaged ({e})")
            if kind == "f": b = _unfilter(b, self.head["w"])
            if len(b) != r: raise ValueError(f"{self.f.name}: section {k} has {len(b)} bytes, {r} expected")
            self._k, self._b = k, b
        return self._b

    def read(self, n=-1):
        end = self.size if n is None or n < 0 else min(self.size, self.pos + n); out = []
        for k, (a, r, q, z, kind) in enumerate(self.sect):
            if a + r <= self.pos: continue
            if a >= end: break
            b = self._section(k); i, j = self.pos - a, min(r, end - a); out.append(b if i == 0 and j == r else b[i:j]); self.pos = a + j
        return out[0] if len(out) == 1 else b"".join(out)

    def seek(self, pos, whence=0): self.pos = max(0, pos + (0 if whence == 0 else self.pos if whence == 1 else self.size)); return self.pos
    def tell(self): return self.pos
    def close(self): self._k = self._b = None; self.f.close()
    def __enter__(self): return self
    def __exit__(self, *a): self.close()


class _Writer:
    """collects what is written; the file appears when the 'with' block ends well (an error inside leaves nothing half written)"""
    def __init__(self, path, layout, level): self.path, self.layout, self.level, self.b = path, layout, level, []
    def write(self, b): self.b.append(bytes(b)); return len(b)
    def __enter__(self): return self
    def __exit__(self, et, ev, tb):
        if et is not None: return False
        data = b"".join(self.b); self.b = []
        with builtins.open(self.path, "wb") as f: f.write(pack(data, self.layout, self.level) if on() else data)
        return False


def packed(path):
    with builtins.open(path, "rb") as f: return f.read(len(MAGIC)) == MAGIC
def opened(path):
    """a walking map / field cache opened for reading, whichever way it is stored"""
    return Reader(path) if packed(path) else builtins.open(path, "rb")
def create(path, layout=None, level=LEVEL):
    """with create(path) as f: f.write(head length, head, grid, fields ...) - layout (w, cells) for a file without a grid (fields_clean.bin)"""
    return _Writer(path, layout, level)
def read(path):
    with opened(path) as f: return f.read()
def size(path):
    """bytes of the unpacked content (= the old file's size)"""
    if not packed(path): return os.path.getsize(path)
    with Reader(path) as f: return f.size
def crc(path):
    """crc32 of the unpacked content"""
    if not packed(path):
        with builtins.open(path, "rb") as f: return zlib.crc32(f.read())
    with Reader(path) as f: return int(f.head["crc"])


def is_nav(name):
    b = os.path.basename(name).lower(); return b.startswith("nav_") and b.endswith(".bin") and b != "nav_bld.bin"
def convert(path, to_packed=True):
    """store a file the other way: written beside it, read back and compared, swapped in with the old date (the date tells the brain and the build steps
    whether the map changed - it did not) -> (bytes before, bytes after), None = already so / no walking map / changed meanwhile"""
    st = os.stat(path)
    if packed(path) == to_packed: return None
    data = read(path)
    if to_packed:
        layout = None
        if not is_nav(path):
            m = json.loads(data[4:4 + struct.unpack_from("<I", data, 0)[0]]); n = len(m.get("names") or ())
            if not n: return None
            q = (len(data) - 4 - struct.unpack_from("<I", data, 0)[0]) // (2 * n); layout = (q, q)   # no row length in the head: one long row
        try: out = pack(data, layout)
        except (ValueError, KeyError, struct.error): return None
    else: out = data
    tmp = path + ".pktmp"
    try:
        with builtins.open(tmp, "wb") as f: f.write(out); f.flush(); os.fsync(f.fileno())
        if read(tmp) != data or crc(tmp) != zlib.crc32(data): raise ValueError(f"{path}: the converted copy does not read back the same")
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns)); s2 = os.stat(path)
        if (s2.st_size, s2.st_mtime_ns) != (st.st_size, st.st_mtime_ns): return None
        os.replace(tmp, path)
    finally:
        try: os.remove(tmp)
        except OSError: pass
    return st.st_size, len(out)
def pack_folder(folder, log=None):
    """every unpacked walking map of a level folder (the spares a bake or an old build left) -> (files, bytes saved). Called by the jobs that hold the
    folder's lock (tools/navlearn_auto.py, tools/mapbuild.py)"""
    n = s = 0
    if not on() or not os.path.isdir(folder): return 0, 0
    for f in sorted(os.listdir(folder)):
        if not is_nav(f): continue
        try: r = convert(os.path.join(folder, f))
        except (OSError, ValueError) as e:
            if log: log(f"{f} not packed: {e!r}")
            continue
        if r: n += 1; s += r[0] - r[1]
    if n and log: log(f"{n} walking-map files packed, {s / 1048576:.0f} MB less")
    return n, s
