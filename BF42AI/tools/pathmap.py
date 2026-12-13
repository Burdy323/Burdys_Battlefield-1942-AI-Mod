import struct
def load(path):
    b = open(path, 'rb').read(); p = 0
    def i32():
        nonlocal p; v = struct.unpack_from('<i', b, p)[0]; p += 4; return v
    hdr = [i32() for _ in range(5)]; n = i32(); presets = [i32() for _ in range(n)]
    tx, ty, sh = hdr[0], hdr[1], hdr[2]; nt = (1 << tx) * (1 << ty); size = 1 << sh   # tiles per axis = 2^hdr0, tile = 2^hdr2 cells
    tiles = []
    for _ in range(nt):
        k = i32()
        if k < 0: tiles.append(b[p:p + size * size // 8]); p += size * size // 8
        else: tiles.append(presets[k])
    assert p == len(b), (p, len(b))
    return hdr, presets, tiles, size, 1 << tx
