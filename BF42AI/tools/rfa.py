import struct, sys
def lzo1x(src, outlen):
    """Pure-python LZO1X-1 decompressor (standard algorithm)."""
    dst = bytearray(); ip = 0; n = len(src)
    def getlen(base):
        nonlocal ip
        t = 0
        while src[ip] == 0: t += 255; ip += 1
        t += src[ip]; ip += 1
        return t + base
    t = src[ip]
    if t > 17:
        ip += 1; t -= 17; dst += src[ip:ip+t]; ip += t; state = 4 if t >= 4 else t
        t = src[ip]; ip += 1
        if t < 16 and state < 4 and False: pass
    else:
        state = 0; ip += 1
    first = True
    while True:
        if not first: t = src[ip]; ip += 1
        first = False
        if t < 16:
            if state == 0:
                if t == 0: t = getlen(15)
                t += 3; dst += src[ip:ip+t]; ip += t; state = 4; continue
            elif state < 4:
                m = len(dst) - 1 - (t >> 2) - (src[ip] << 2); ip += 1
                for _ in range(2): dst.append(dst[m]); m += 1
                state = t & 3; dst += src[ip:ip+state]; ip += state; continue
            else:
                m = len(dst) - 1 - 0x800 - (t >> 2) - (src[ip] << 2); ip += 1
                for _ in range(3): dst.append(dst[m]); m += 1
                state = t & 3; dst += src[ip:ip+state]; ip += state; continue
        if t >= 64:
            m = len(dst) - 1 - ((t >> 2) & 7) - (src[ip] << 3); ip += 1; ln = (t >> 5) - 1 + 2
        elif t >= 32:
            ln = t & 31
            if ln == 0: ln = getlen(31)
            ln += 2; d = struct.unpack_from('<H', src, ip)[0]; ip += 2; m = len(dst) - 1 - (d >> 2); state_t = d & 3
        else:
            ln = t & 7
            if ln == 0: ln = getlen(7)
            ln += 2; d = struct.unpack_from('<H', src, ip)[0]; ip += 2
            m = len(dst) - ((t & 8) << 11) - (d >> 2)
            if m == len(dst): break
            m -= 0x4000
        if t >= 64: state_t = src[ip-1] & 0  # placeholder
        if t >= 64: state = t & 3
        elif t >= 32: state = state_t
        else: state = d & 3
        for _ in range(ln): dst.append(dst[m]); m += 1
        dst += src[ip:ip+state]; ip += state
        if len(dst) >= outlen and ip >= n: break
    return bytes(dst)
def entries(d):
    o = struct.unpack_from('<I', d, 0)[0]; n = struct.unpack_from('<I', d, o)[0]; p = o + 4; out = []
    for _ in range(n):
        L = struct.unpack_from('<I', d, p)[0]; name = d[p+4:p+4+L].decode('latin1'); p += 4 + L
        cs, us, off, a, b, c = struct.unpack_from('<6I', d, p); p += 24; out.append((name, cs, us, off, a, b, c))
    return out
