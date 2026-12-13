import struct
MAGIC = 0xEB97C2FA
def colmeshes(b):
    """BF1942 .sm v10: -> list of (verts[(x,y,z,mat)], faces[(a,b,c,mat)]). Layout verified on stalingrad1_m1 (REFERENCE 7.2b)."""
    v = struct.unpack_from('<i', b, 0)[0]
    if v == 10: n = struct.unpack_from('<i', b, 0x21)[0]; o = 0x25      # byte 0x20 = flag 0/1, meaning [U]
    elif v == 9: n = struct.unpack_from('<i', b, 0x20)[0]; o = 0x24
    else: raise ValueError('sm version %d' % v)
    out = []
    for _ in range(n):
        size, magic, ver = struct.unpack_from('<iIi', b, o)
        if magic != MAGIC: raise ValueError('magic %x at %#x' % (magic, o))
        p = o + 12; nv = struct.unpack_from('<i', b, p)[0]; p += 4
        V = [struct.unpack_from('<3fH', b, p + 16 * k) for k in range(nv)]; p += 16 * nv
        nf = struct.unpack_from('<i', b, p)[0]; p += 4
        F = [struct.unpack_from('<4H', b, p + 8 * k) for k in range(nf)]
        out.append((V, F, ver)); o += 4 + size
    return out
