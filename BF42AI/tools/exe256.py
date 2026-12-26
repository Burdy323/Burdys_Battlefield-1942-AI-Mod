"""s8t466: raise BF1942.exe's two 64-player clamps to 256 (GameLogic maxNrOfPlayers 0x4A82A0, game.serverMaxPlayers 0x421953).
Also bf1942/game/aidefault.con in Mods/bf1942/Archives/bf1942/Game.rfa: aiSettings.setMaxNBots 64 -> 255 (the co-op / SP bot fill stops at it).
Also the Multiplayer > Create Server 'Max Players' box: Mods/bf1942/Archives/menu.rfa entry menu/CreateGameMenuPage1 stores it as
default text "12", min 2, max 64 (u32 at 0x2470) -> max 256 (every mod uses the base game's page; menu.rfa is not in contentCrc32.con).
usage: python tools/exe256.py [path to BF1942.exe] [--undo]
Checks every original byte first (refuses any other exe / menu), keeps backups BF1942_original_64players.exe.bak and
menu_original_64players.rfa.bak next to the exe; the menu is rewritten with tools/rfapatch.py (self-tested, every other entry identical).
See HANDOFF s8t466 / REFERENCE 10 '64-PLAYER CAP'."""
import sys, os, struct, shutil, hashlib
P = [  # (VA, original bytes, patched bytes)
 (0x4A82B2, "83F840 89461C 7E07 C7461C40000000", "3D00010000 7E05 B800010000 89461C"),
 (0x421957, "22", "24"),
 (0x42195D, "83F840 C681A000000000 7E05 B840000000 8B0DAC1E9700 898130050000 33C0 C3 9090",
            "C681A000000000 3D00010000 7E05 B800010000 8B0DAC1E9700 898130050000 33C0 C3"),
]
def v2f(d, va):
    pe = struct.unpack_from('<I', d, 0x3c)[0]; ns = struct.unpack_from('<H', d, pe + 6)[0]; osz = struct.unpack_from('<H', d, pe + 20)[0]
    base = struct.unpack_from('<I', d, pe + 52)[0]
    for i in range(ns):
        o = pe + 24 + osz + 40 * i; vs, rva, rs, ro = struct.unpack_from('<IIII', d, o + 8)
        if base + rva <= va < base + rva + rs: return ro + va - base - rva
    raise ValueError(hex(va))
def main():
    a = [x for x in sys.argv[1:] if not x.startswith('--')]; undo = '--undo' in sys.argv
    exe = a[0] if a else os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'BF1942.exe')
    exe = os.path.abspath(exe); bak = os.path.join(os.path.dirname(exe), 'BF1942_original_64players.exe.bak')
    d = bytearray(open(exe, 'rb').read()); ch = 0
    for va, old, new in P:
        o, n = (bytes.fromhex(x.replace(' ', '')) for x in ((new, old) if undo else (old, new))); f = v2f(d, va); cur = bytes(d[f:f + len(o)])
        if cur == n: print(hex(va), 'already done'); continue
        if cur != o: sys.exit('%s: unexpected bytes %s - not the exe this patch is for, nothing written' % (hex(va), cur.hex()))
        d[f:f + len(n)] = n; ch += 1; print(hex(va), cur.hex(), '->', n.hex())
    if not ch: return
    if not undo and not os.path.exists(bak): shutil.copy2(exe, bak); print('backup', bak)
    tmp = exe + '.tmp'; open(tmp, 'wb').write(d); os.replace(tmp, exe); print('written', exe, hashlib.sha256(d).hexdigest())
MENU_ENTRY, MENU_OFF = 'menu/creategamemenupage1', 0x2470
MENU_HEAD = bytes.fromhex('110002000000313202000000')   # field 0x11, text "12", min 2 - right before the max
def menu(game, undo):
    import subprocess, tempfile
    here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here); import gamefs
    arc = os.path.join(game, 'Mods', 'bf1942', 'Archives', 'menu.rfa'); bak = os.path.join(game, 'menu_original_64players.rfa.bak')
    b = bytearray(gamefs.read_entries([arc], lambda n: n == MENU_ENTRY)[MENU_ENTRY][1])
    old, new = (256, 64) if undo else (64, 256)
    if b[MENU_OFF - 12:MENU_OFF] != MENU_HEAD: sys.exit('menu: unexpected Create Game page - nothing written')
    cur = int.from_bytes(b[MENU_OFF:MENU_OFF + 4], 'little')
    if cur == new: print('menu Max Players already', new); return
    if cur != old: sys.exit('menu: Max Players max is %d, expected %d - nothing written' % (cur, old))
    b[MENU_OFF:MENU_OFF + 4] = new.to_bytes(4, 'little')
    with tempfile.TemporaryDirectory() as t:
        ent = os.path.join(t, 'page1'); out = os.path.join(t, 'menu.rfa'); open(ent, 'wb').write(b)
        subprocess.run([sys.executable, os.path.join(here, 'rfapatch.py'), arc, out, MENU_ENTRY + '=' + ent], check=True)
        if not undo and not os.path.exists(bak): shutil.copy2(arc, bak); print('backup', bak)
        shutil.copyfile(out, arc + '.tmp'); os.replace(arc + '.tmp', arc)
    print('menu Max Players max', cur, '->', new)
AIDEF_ENTRY = 'bf1942/game/aidefault.con'   # in Mods/bf1942/Archives/bf1942/Game.rfa; run at every level load (FH has no own copy)
def aidefault(game, undo):
    """the co-op / SP bot fill (0x4A8CBA, 0x4A9251, 0x4B11FC) also stops when the AI's max bots ([0xA89778]+8) minus the bot vector
    count is 0; aidefault.con sets it with 'aiSettings.setMaxNBots 64' (live read s8t466: maxNrOfPlayers 200, max bots 64, 64 bots).
    255 = every bot id (255 - counter) down to 0 with one human."""
    import subprocess, tempfile
    here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here); import rfa, lzo
    arc = os.path.join(game, 'Mods', 'bf1942', 'Archives', 'bf1942', 'Game.rfa'); bak = os.path.join(game, 'Game_original_64bots.rfa.bak')
    d = open(arc, 'rb').read(); e = [e for e in rfa.entries(d) if e[0].replace('\\', '/').lower() == AIDEF_ENTRY]
    if len(e) != 1: sys.exit('Game.rfa: no single %s - nothing written' % AIDEF_ENTRY)
    e = e[0]; b = lzo.read(d, e) if e[1] != e[2] else d[e[3]:e[3] + e[2]]
    old, new = (b'aiSettings.setMaxNBots 255', b'aiSettings.setMaxNBots 64') if undo else (b'aiSettings.setMaxNBots 64', b'aiSettings.setMaxNBots 255')
    if b.count(new) == 1 and b.count(old) == 0: print('aidefault already', new.decode()); return
    if b.count(old) != 1: sys.exit('Game.rfa aidefault.con: no single %r - nothing written' % old)
    with tempfile.TemporaryDirectory() as t:
        ent = os.path.join(t, 'aidefault.con'); out = os.path.join(t, 'Game.rfa'); open(ent, 'wb').write(b.replace(old, new))
        subprocess.run([sys.executable, os.path.join(here, 'rfapatch.py'), arc, out, 'game/aidefault.con=' + ent], check=True)
        if not undo and not os.path.exists(bak): shutil.copy2(arc, bak); print('backup', bak)
        shutil.copyfile(out, arc + '.tmp'); os.replace(arc + '.tmp', arc)
    print('aidefault', old.decode(), '->', new.decode())
if __name__ == '__main__':
    main()
    a = [x for x in sys.argv[1:] if not x.startswith('--')]
    exe = os.path.abspath(a[0]) if a else os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'BF1942.exe'))
    menu(os.path.dirname(exe), '--undo' in sys.argv)
    aidefault(os.path.dirname(exe), '--undo' in sys.argv)
