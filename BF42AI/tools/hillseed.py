"""s8t500 HILLSPEED seed: how fast each vehicle type really drives uphill, from the VDRV lines of the stored round logs (one every few seconds per brain driver)
-> hill_learned.json {"types": {template: [[seconds, metres] per climb bin]}} (brainlib/hillspeed.py reads and carries it on).
usage: py tools/hillseed.py [log.gz ...] [--show] [--write]      (no log named: all of logs/bf42brain_*.log.gz)"""
import sys, os, re, json, gzip, math, glob, collections, concurrent.futures as cf
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, H)
SAMPLE_S = 2.0   # [D] what one line counts
LINE = re.compile(r" VDRV bot\d+ (\S+) (\S+) mode .*? pos \(([\d.]+),([\d.]+)\) B-hd (-?\d+) .*? spd ([\d.]+) .*? ctl ([+-]?\d)/\S+ why (\S+)")


def one(p):
    from brainlib import hillspeed as HS, vnav
    vn = None; key = None; D = collections.defaultdict(lambda: [[0.0, 0.0] for _ in HS.BINS])
    for l in (gzip.open if p.endswith(".gz") else open)(p, "rt", encoding="latin1"):
        if key is None:
            m = re.search(r"Maps[\\/]+([A-Za-z0-9_\-' ]+)[\\/]", l)
            if m and os.path.exists(f"{H}/Maps/{m[1]}/vnav.bin"): key = m[1]; vn = vnav.VNav(f"{H}/Maps/{key}/vnav.bin"); HS.load(vn, f"{H}/Maps/{key}/climb.bin")
        if vn is None or " VDRV " not in l: continue
        m = LINE.search(l)
        if not m or m[2] in ("plane", "heli", "ship", "boat") or int(m[7]) != 1 or m[8] != "follow": continue
        b = HS.bin_at(vn, float(m[3]), float(m[4]), math.radians(float(m[5])))
        if b is not None: r = D[m[1].lower()][b]; r[0] += SAMPLE_S; r[1] += SAMPLE_S * min(float(m[6]), 25.0)
    return key, dict(D)


def main():
    from brainlib import hillspeed as HS
    F = [a for a in sys.argv[1:] if not a.startswith("--")] or sorted(glob.glob(H + "/logs/bf42brain_*.log.gz")); T = {}; n = collections.Counter()
    with cf.ProcessPoolExecutor(7) as ex:
        for key, D in ex.map(one, F):
            n[key] += 1
            for k, r in D.items():
                q = T.setdefault(k, [[0.0, 0.0] for _ in HS.BINS])
                for i, (a, b) in enumerate(r): q[i][0] += a; q[i][1] += b
    print(len(F), "logs of", len(n), "maps,", len(T), "vehicle types")
    if "--show" in sys.argv:
        for k, r in sorted(T.items(), key=lambda t: -sum(q[0] for q in t[1])):
            x = HS.extras(r); print(f"{k:24s}", " | ".join(f"{q[0]:5.0f} s {q[1] / q[0]:4.1f} m/s" if q[0] else "    -          " for q in r), "| price per metre", None if x is None else [round(v, 1) for v in x])
    if "--write" in sys.argv: HS.write(H + "/hill_learned.json", T); print("written", H + "/hill_learned.json")


if __name__ == "__main__": main()
