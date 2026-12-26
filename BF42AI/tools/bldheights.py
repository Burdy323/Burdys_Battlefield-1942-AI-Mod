"""s8t417 map generator step 'buildings' (tools/mapbuild.py, MAPGEN_VER 30): Maps/<key>/buildings.json - every static object's height and box
from its collision meshes (the rule and the file format: brainlib/bldheights.py; the brain reads the same file and makes it itself when it is missing).
usage: python bldheights.py <BF42AI folder> <map key> <level archives, os.pathsep-separated> <mod chain folders, os.pathsep-separated> <out.json>"""
import os, sys


def main():
    here, key, arcs, chain, out = sys.argv[1:6]
    if here not in sys.path: sys.path.insert(0, here)
    from brainlib import level as _lv, bldheights as B
    _lv.CURRENT.clear(); _lv.CURRENT.update(key=key, level=key, archives=[a for a in arcs.split(os.pathsep) if a], chain=[c for c in chain.split(os.pathsep) if c])
    rows, info = B.compute(here, key, print)
    if rows is None: print(f"buildings: {info}"); return 2
    B.write(out, rows, info, key, getattr(B.compute, "posts", ()))   # s8t500 LOWPOSTS
    hi = sorted(rows, key=lambda r: -r[7])[:5]
    print(f"buildings: {info}; highest " + ", ".join(f"{r[8]} {r[7]:.0f} m" for r in hi) + f"; {len(getattr(B.compute, 'posts', ()))} thin posts of 2.5-4 m")
    return 0


if __name__ == "__main__":
    sys.exit(main())
