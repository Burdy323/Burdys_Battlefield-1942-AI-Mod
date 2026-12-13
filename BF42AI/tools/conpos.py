"""v59z137 (2026-11-19): one reader for 'x/y/z' position values in the game's .con files, for every map tool.
FACT [V XPack2 Mimoyecques.rfa SinglePlayer/ObjectSpawns.con line 328, EA original]: 'Object.absolutePosition 907.196/56.1322.616.016'
(AntiTankGunSpawner, Pak40) - a '.' where the 2nd '/' belongs. Splitting on '/' gave 2 numbers, so vehmap.py and guns.py stopped with
IndexError, the map build never set fast_done, and every Mimoyecques start stayed on the native AI.
Reading: a part with 2+ dots is split at its 2nd dot ('56.1322.616.016' -> '56.1322', '616.016'). [V] terrain (Heightmap.raw, yScale 0.6,
4 m cells) at x 907.2 z 616.0 is 55.56 m, the line's y 56.13 = 0.57 m above ground like the map's other spawns.
[U] what the game itself does with that line (not in BF42AI.log).
Leading-number rule per part as tools/vehmap.fl ('-5.384-' FH, '0.0884857s' Tobruk).
pos3(text) -> [x, y, z] floats, or None when 3 numbers can't be read (callers skip that object, never stop)."""
import re
_LEAD = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


def _num(v):
    m = _LEAD.match(v.strip())
    return float(m.group(0)) if m else None


def pos3(text):
    parts = [p for p in text.split('/')]
    while len(parts) < 3:
        i = next((k for k, p in enumerate(parts) if p.count('.') >= 2), None)
        if i is None: return None
        a, b, rest = parts[i].split('.', 2)
        parts[i:i + 1] = [a + '.' + b, rest]
    out = [_num(p) for p in parts[:3]]
    return None if any(v is None for v in out) else out
