import struct
def lzo1x(src):
    """Port of minilzo lzo1x_decompress (safe python version). s8t441: whole runs are copied at once, not byte by byte (tools/stepbench idea: the same bytes as _old on every entry of the archives, t441 lz.py)"""
    out = bytearray(); ip = 0; n = len(src); t = src[0]; lit = False   # lit: the last thing copied was a run of literals
    if t > 17:
        t -= 17; out += src[1:1 + t]; ip = 1 + t; lit = t >= 4
        if not lit: t = src[ip]; ip += 1
    more = t if ip and not lit else -1   # >= 0: the next instruction byte is read already and is a match
    while True:
        if more >= 0: t = more; more = -1; old = True
        else: t = src[ip]; ip += 1; old = False
        if t < 16 and not old:
            if not lit:   # a run of literals
                if t == 0:
                    t = 15
                    while src[ip] == 0: t += 255; ip += 1
                    t += src[ip]; ip += 1
                out += src[ip:ip + t + 3]; ip += t + 3; lit = True; continue
            m = len(out) - 0x801 - (t >> 2) - (src[ip] << 2); ip += 1; k = 3
        elif t >= 64: m = len(out) - 1 - ((t >> 2) & 7) - (src[ip] << 3); ip += 1; k = (t >> 5) + 1
        elif t >= 32:
            k = t & 31
            if k == 0:
                k = 31
                while src[ip] == 0: k += 255; ip += 1
                k += src[ip]; ip += 1
            m = len(out) - 1 - ((src[ip] | src[ip + 1] << 8) >> 2); ip += 2; k += 2
        elif t >= 16:
            m = len(out) - ((t & 8) << 11); k = t & 7
            if k == 0:
                k = 7
                while src[ip] == 0: k += 255; ip += 1
                k += src[ip]; ip += 1
            m -= (src[ip] | src[ip + 1] << 8) >> 2; ip += 2
            if m == len(out): return bytes(out)
            m -= 0x4000; k += 2
        else: m = len(out) - 1 - (t >> 2) - (src[ip] << 2); ip += 1; k = 2
        if m < 0: raise IndexError("match before the start")
        d = len(out) - m
        if d >= k: out += out[m:m + k]
        else: q = out[m:]; out += (q * (k // d + 1))[:k]
        lit = False; t = src[ip - 2] & 3
        if t: out += src[ip:ip + t]; ip += t; more = src[ip]; ip += 1
def read(d, e):
    # s8t418: an entry stored with uncompressed size 0 is an empty file (EoD objects.rfa e_MuzzSG44/Geometries.con: 20 bytes stored, 0 unpacked - its
    # segment is no valid stream and crashed every EoD map build in 1-3 s)
    if e[2] == 0: return b''
    off = e[3]; n = struct.unpack_from('<I', d, off)[0]; segs = [struct.unpack_from('<3I', d, off + 4 + 12 * k) for k in range(n)]
    base = off + 4 + 12 * n; out = b''
    for cs, us, so in segs: out += lzo1x(d[base + so: base + so + cs])
    return out
