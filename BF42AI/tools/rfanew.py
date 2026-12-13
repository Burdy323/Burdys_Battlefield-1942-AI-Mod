"""rfanew.py - write a NEW Battlefield 1942 .rfa archive (e.g. a level patch archive <Level>_NNN.rfa) from a folder tree.
2026-11-28 (USER: 'Can you make a coop variant for Omaha_Charlie-Sector-1944.rfa?' - the co-op files + game-made pathmaps went into
Mods/FH/Archives/bf1942/levels/Omaha_Charlie-Sector-1944_001.rfa; tools/rfapatch.py can only replace entries of an existing archive).

Layout as tools/rfapatch.py documents it (FACTS from the stock / FH level archives): bytes 0-3 = offset of the entry table, bytes 4-155
copied from a template archive (4-7 = 1 'compressed'), entry data from byte 156, table = count + (name length, name, compressed size,
size, offset, 3 dwords), then 4 tail bytes (0). Every entry is stored compressed as segments of at most 32768 bytes (the stock layout),
each segment a literal-only LZO1X stream (rfapatch.lzo_literal - the form the game has read since s8t117; LD_Omaha_Day1.rfa stores its
524288-byte Heightmap.raw the same way: 526612 bytes). The 3 unknown dwords per entry are written as 0, 0, 0xFFFFFFFF (the most common
value in the FH level archives). [V 2026-11-28: the 1.6 dedicated server loaded such an archive and ran its co-op scripts.]

usage: python rfanew.py <template.rfa> <src folder> <out.rfa>      (entry names = paths below <src folder>, '/' separated)
       template: any stock patch archive, e.g. Mods/bf1942/Archives/bf1942/levels/Omaha_Beach_003.rfa"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rfa, lzo
from rfapatch import lzo_literal

SEG = 32768

def segments(b):
    n = len(b); cuts = list(range(0, n, SEG)) + [n]
    if len(cuts) > 2 and cuts[-1] - cuts[-2] < 4: cuts[-2] = cuts[-1] - 4      # last segment >= 4 bytes (literal stream minimum)
    return [b[cuts[i]:cuts[i + 1]] for i in range(len(cuts) - 1)]

def entry_blob(b):
    assert len(b) >= 4
    raw = segments(b); segs = [lzo_literal(s) for s in raw]
    tab = struct.pack("<I", len(segs)); off = 0
    for z, r in zip(segs, raw): tab += struct.pack("<3I", len(z), len(r), off); off += len(z)
    return tab + b"".join(segs)

def build(template, files):
    """files = [(entry name, bytes)] -> archive bytes"""
    t = open(template, "rb").read()
    out = bytearray(t[:156]); recs = []
    for name, b in files:
        blob = entry_blob(b); recs.append((name, len(blob), len(b), len(out))); out += blob
    struct.pack_into("<I", out, 0, len(out))
    tab = struct.pack("<I", len(recs))
    for name, cs, us, off in recs:
        nm = name.encode("latin1"); tab += struct.pack("<I", len(nm)) + nm + struct.pack("<6I", cs, us, off, 0, 0, 0xFFFFFFFF)
    return bytes(out) + tab + b"\0\0\0\0"

def read_back(d):
    """{name: bytes} through both readers (lzo.read and rfa.lzo1x per segment)"""
    res = {}
    for e in rfa.entries(d):
        name, cs, us, off = e[:4]
        a = lzo.read(d, e)
        n = struct.unpack_from("<I", d, off)[0]; base = off + 4 + 12 * n; b = b""
        for j in range(n):
            scs, sus, soff = struct.unpack_from("<3I", d, off + 4 + 12 * j); b += rfa.lzo1x(d[base + soff:base + soff + scs], sus)
        assert a == b, name
        res[name] = a
    return res

if __name__ == "__main__":
    template, src, dst = sys.argv[1:4]
    files = []
    for dp, _, fs in os.walk(src):
        for f in sorted(fs):
            p = os.path.join(dp, f); files.append((os.path.relpath(p, src).replace("\\", "/"), open(p, "rb").read()))
    files.sort(key=lambda x: x[0].lower())
    d = build(template, files)
    back = read_back(d)
    assert list(back) == [n for n, _ in files] and all(back[n] == b for n, b in files), "read-back mismatch"
    open(dst, "wb").write(d)
    print(f"rfanew: {len(files)} entries, {sum(len(b) for _, b in files)} bytes of content -> {len(d)} bytes {dst}; both LZO readers read every entry back identically")
