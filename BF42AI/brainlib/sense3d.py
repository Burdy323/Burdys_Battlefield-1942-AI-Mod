"""v46a 3D sensing by the bot's own rays (user 14:49: vision-based navigation of buildings / storeys is the end goal; phase 1 = sensing
and logging only, no behaviour change). FACTS: DLL 'rayx <id> <bot> sx sy sz vx vy vz' casts from s along v (v = full length), skips the
bot's own body, returns kind (0 none / 1 object / 2 terrain), dist, hit pos, normal, hit object and its vtable (static objects 0x8F6400,
soldier body 0x8EB128 per HANDOFF). STUCK logs: 146/415 stuck events = bots 7-10 m above the terrain in the buildings at the Soviet
and German HQs (upper-floor spawns OpenSpawnPoint_Russianside_4/5/7 at y 41.8-48.8; the 2D pathmap is ground level only).
DESIGN (values are design choices): a scan = for DIRS directions: 2 wall rays (knee/chest height, WALL_M long) + floor rays straight
down at 1..FLOOR_STEPS m along the direction, starting FLOOR_UP m above the bot's feet, DOWN_M long. Scans run for bots more than
HIGH_M above the terrain, at most one bot per brain loop, each bot every SCAN_EVERY_S."""
import math

DIRS = 12
WALL_H = (0.4, 1.3)
WALL_M = 5.0
FLOOR_STEPS = (1.0, 2.0, 3.0, 4.0)
FLOOR_UP, DOWN_M = 1.6, 6.0
HIGH_M = 3.0
SCAN_EVERY_S = 6.0
VT_NAMES = {"008F6400": "static", "008EB128": "soldier"}


class Sense3D:
    def __init__(self, ctx):
        self.ctx = ctx; self.last = {}; self.scans = {}   # bot -> time of last scan; bot -> last scan result

    def due(self, now):
        """the bot most overdue for a scan (above HIGH_M), or None."""
        best = None
        for i, b in self.ctx.bots.items():
            if b.get("kind") != 2 or b.get("terr") is None or b["y"] - b["terr"] < HIGH_M: continue
            t = self.last.get(i, -1e9)
            if now - t >= SCAN_EVERY_S and (best is None or t < best[1]): best = (i, t)
        return best[0] if best else None

    def scan(self, i, b, now):
        x, y, z = b["x"], b["y"], b["z"]; reqs = {}
        reqs[f"s{i}_d"] = (i, (x, y + FLOOR_UP, z), (0.0, -DOWN_M, 0.0))
        for n in range(DIRS):
            a = 360.0 * n / DIRS; s, c = math.sin(math.radians(a)), math.cos(math.radians(a))
            for h in WALL_H: reqs[f"s{i}_{n}w{h}"] = (i, (x, y + h, z), (s * WALL_M, 0.0, c * WALL_M))
            for d in FLOOR_STEPS: reqs[f"s{i}_{n}f{d}"] = (i, (x + s * d, y + FLOOR_UP, z + c * d), (0.0, -DOWN_M, 0.0))
        res = self.ctx.cast_batch(reqs); self.last[i] = now if i >= 0 else 0; self.ctx.inc("s3d_scans"); self.ctx.inc("s3d_rays", len(reqs))

        def fl(key):   # floor height relative to the feet (m), or None
            r = res.get(key)
            if not r or r[0] == 0: return None
            return FLOOR_UP - r[1]

        out = {"own": fl(f"s{i}_d"), "dirs": []}
        for n in range(DIRS):
            walls = []
            for h in WALL_H:
                r = res.get(f"s{i}_{n}w{h}")
                walls.append(None if not r or r[0] == 0 else (r[1], VT_NAMES.get(r[2].upper().rjust(8, "0")[-8:], r[2]) if r[2] != "?" else "?"))
            out["dirs"].append((360.0 * n / DIRS, walls, [fl(f"s{i}_{n}f{d}") for d in FLOOR_STEPS]))
            for w_ in walls:
                if w_: self.ctx.inc("s3d_wall_" + str(w_[1]))
        if i >= 0: self.scans[i] = (now, x, y, z, out)
        if i < 0 or self.ctx.stats.get("s3d_log", 0) < 80:
            self.ctx.inc("s3d_log")
            def f1(v): return "-" if v is None else f"{v:+.1f}"
            parts = []
            for a, walls, fls in out["dirs"]:
                ws = "/".join("-" if w_ is None else f"{w_[0]:.1f}" for w_ in walls)
                parts.append(f"{a:.0f}:{ws} f{','.join(f1(v) for v in fls)}")
            self.ctx.log(f"SCAN3D bot{i} at ({x:.1f},{y:.1f},{z:.1f}) agl {y - b['terr']:.1f} own floor {f1(out['own'])} | " + " | ".join(parts))
        return out


# v46b one-time SURVEY at brain start (validation of the sensing on known geometry, not used for behaviour): the same scan from the
# Soviet-HQ building's spawn points (facts: Stalingrad Conquest/SoldierSpawns.con OpenSpawnPoint_Russianside_3..7 - storeys at y
# 38.27 / 41.78 / 45.42 / 48.77; 4/5/6 share x,z) with the caster-body rule off (bot index -1).
SURVEY = (("Russianside_3", 523.471, 38.268, 275.008), ("Russianside_4", 522.951, 41.778, 271.264),
          ("Russianside_5", 522.951, 45.418, 271.264), ("Russianside_6", 522.951, 48.772, 271.264),
          ("Russianside_7", 518.895, 48.772, 276.984))


def survey(s3d):
    for name, x, y, z in SURVEY:
        s3d.ctx.log(f"SURVEY {name}")
        s3d.scan(-1, {"x": x, "y": y, "z": z, "terr": 37.8}, 0.0)
