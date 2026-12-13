"""rfapatch.py - replace text entries of a small Battlefield 1942 .rfa archive (level patch archives: <Level>_003.rfa).

FACTS [V GuadalCanal_003.rfa / Midway_003.rfa, the archives of s8t117 / s8t119 that the game has loaded since 2026-11-10]:
  - bytes 0-3 = offset of the entry table; bytes 4-155 are kept as they are (4-7 = 1 'compressed', the rest is not understood [U]);
  - entry data from byte 156 on, one after the other, no padding; the table follows the last entry; after the table come 4 bytes that
    are kept as they are [U meaning];
  - table: count, then per entry: name length, name, compressed size, size, offset, 3 more dwords (kept as they are);
  - a compressed entry = segment count n, n x (compressed size, size, offset inside the entry's data), the LZO1X data; the entry's
    compressed size counts the segment table;
  - the writer stores a changed entry as ONE segment holding a literal-only LZO1X stream (bigger than the text, valid for every LZO1X
    reader); the original archives hold up to 8.7 kB in one segment.

Use:  python3 rfapatch.py <in.rfa> <out.rfa> [<entry name ending>=<file with the new bytes> ...]
With no replacement the output must be byte-identical to the input (the self-test the tool always runs first)."""
import struct, sys
import rfa, lzo

SEG_MAX = 32768   # [D] one segment only below this size; a bigger entry is refused (not needed so far)

def lzo_literal(b):
    """literal-only LZO1X stream for b (len >= 4)"""
    n = len(b); assert n >= 4
    if n <= 238: head = bytes([17 + n])
    else:
        r = n - 18; head = b"\x00"
        while r > 255: head += b"\x00"; r -= 255
        head += bytes([r])
    return head + b + b"\x11\x00\x00"

def build(d, repl):
    """d = archive bytes, repl = {entry index: new bytes} -> new archive bytes"""
    E = rfa.entries(d); o = struct.unpack_from("<I", d, 0)[0]
    p = o + 4
    for e in E: p += 4 + len(e[0].encode("latin1")) + 24
    tail = d[p:]; first = min(e[3] for e in E); out = bytearray(d[:first]); tab = b""
    order = sorted(range(len(E)), key=lambda k: E[k][3]); new = {}
    for k in order:
        name, cs, us, off, a, b, c = E[k]
        if k in repl:
            nb = repl[k]; assert 4 <= len(nb) < SEG_MAX, (name, len(nb))
            z = lzo_literal(nb); blob = struct.pack("<I3I", 1, len(z), len(nb), 0) + z
            assert lzo.lzo1x(z) == nb and rfa.lzo1x(z, len(nb)) == nb, name
            new[k] = (len(blob), len(nb), len(out)); out += blob
        else:
            if cs != us:
                n = struct.unpack_from("<I", d, off)[0]; ext = 4 + 12 * n + sum(struct.unpack_from("<3I", d, off + 4 + 12 * j)[0] for j in range(n))
            else: ext = us
            new[k] = (cs, us, len(out)); out += d[off:off + ext]
    struct.pack_into("<I", out, 0, len(out)); tab = struct.pack("<I", len(E))
    for k, (name, cs, us, off, a, b, c) in enumerate(E):
        nm = name.encode("latin1"); tab += struct.pack("<I", len(nm)) + nm + struct.pack("<6I", new[k][0], new[k][1], new[k][2], a, b, c)
    return bytes(out) + tab + tail

def content(d):
    return {e[0]: (lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]) for e in rfa.entries(d)}

if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]; d = open(src, "rb").read()
    assert build(d, {}) == d, "round trip of the untouched archive is not byte-identical - layout not as assumed, nothing written"
    E = rfa.entries(d); repl = {}
    for a in sys.argv[3:]:
        end, f = a.split("=", 1); hit = [k for k, e in enumerate(E) if e[0].replace("\\", "/").lower().endswith(end.lower())]
        assert len(hit) == 1, (end, [E[k][0] for k in hit]); repl[hit[0]] = open(f, "rb").read()
    out = build(d, repl); c0, c1 = content(d), content(out)
    assert list(c0) == list(c1)
    for k, e in enumerate(E):
        if k in repl: assert c1[e[0]] == repl[k], e[0]
        else: assert c1[e[0]] == c0[e[0]], e[0]
    assert build(out, {}) == out
    open(dst, "wb").write(out)
    print(f"rfapatch: {len(E)} entries, {len(repl)} replaced ({', '.join(E[k][0].split('/')[-2] + '/' + E[k][0].split('/')[-1] for k in repl)}), {len(d)} -> {len(out)} bytes, every other entry identical, both LZO readers read the new entries")
