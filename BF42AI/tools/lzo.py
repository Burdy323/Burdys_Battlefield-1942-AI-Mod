import struct
def lzo1x(src):
    """Port of minilzo lzo1x_decompress (safe python version)."""
    out = bytearray(); ip = 0
    def ext(base):
        nonlocal ip
        t = 0
        while src[ip] == 0: t += 255; ip += 1
        t += src[ip]; ip += 1; return base + t
    def cp(m, n):
        for _ in range(n): out.append(out[m]); m += 1
    state = 'loop'; t = src[ip]
    if t > 17:
        ip += 1; t -= 17
        if t < 4: state = 'match_next'
        else: out.extend(src[ip:ip+t]); ip += t; state = 'first_lit'
    while True:
        if state == 'loop':
            t = src[ip]; ip += 1
            if t >= 16: state = 'match'; continue
            if t == 0: t = ext(15)
            out.extend(src[ip:ip+t+3]); ip += t + 3; state = 'first_lit'; continue
        if state == 'first_lit':
            t = src[ip]; ip += 1
            if t >= 16: state = 'match'; continue
            m = len(out) - (1 + 0x0800) - (t >> 2) - (src[ip] << 2); ip += 1
            cp(m, 3); state = 'done'; continue
        if state == 'match':
            if t >= 64:
                m = len(out) - 1 - ((t >> 2) & 7) - (src[ip] << 3); ip += 1; cp(m, (t >> 5) - 1 + 2)
            elif t >= 32:
                t &= 31
                if t == 0: t = ext(31)
                m = len(out) - 1 - (struct.unpack_from('<H', src, ip)[0] >> 2); ip += 2; cp(m, t + 2)
            elif t >= 16:
                m = len(out) - ((t & 8) << 11); t &= 7
                if t == 0: t = ext(7)
                m -= struct.unpack_from('<H', src, ip)[0] >> 2; ip += 2
                if m == len(out): return bytes(out)
                m -= 0x4000; cp(m, t + 2)
            else:
                m = len(out) - 1 - (t >> 2) - (src[ip] << 2); ip += 1; cp(m, 2)
            state = 'done'; continue
        if state == 'done':
            t = src[ip - 2] & 3
            if t == 0: state = 'loop'; continue
            state = 'match_next'; continue
        if state == 'match_next':
            out.extend(src[ip:ip+t]); ip += t; t = src[ip]; ip += 1; state = 'match'; continue
def read(d, e):
    # s8t418: an entry stored with uncompressed size 0 is an empty file (EoD objects.rfa e_MuzzSG44/Geometries.con: 20 bytes stored, 0 unpacked - its
    # segment is no valid stream and crashed every EoD map build in 1-3 s)
    if e[2] == 0: return b''
    off = e[3]; n = struct.unpack_from('<I', d, off)[0]; segs = [struct.unpack_from('<3I', d, off + 4 + 12 * k) for k in range(n)]
    base = off + 4 + 12 * n; out = b''
    for cs, us, so in segs: out += lzo1x(d[base + so: base + so + cs])
    return out
