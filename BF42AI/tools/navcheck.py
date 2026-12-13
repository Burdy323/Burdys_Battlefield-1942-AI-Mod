"""navcheck.py (v49s, 2026-10-31) - OFFLINE regression checks for the navigation fixes (no game needed; stdlib only).
Each check replays a case seen in a live run and asserts the fixed behaviour. Run from BF42AI\\tools:  python navcheck.py
  door      t97j bot20: a window walk goes to the building's street door (482.25,297.0)
  exit      t97j bot20: leaving the building above (481,290) ends at a street door with an open street cell, not behind the wall at (480.75,301.25)
  unreach   spots with no street door are skipped (15821; 21084 after v49w)
  lanejoin  t97h bot9: a flank via path from the German HQ wall (537.2,394.1) is NOT joined through the wall (start cell (536,392))
  threat0   the team threat field with zero exposure equals the nav file's static field cell for cell
  hairpin   t97l-n: the follower list ends at the stair switchback corner (513.25,41.09,355.5) where 9 bots fell
  arcade    t97o bot8 (USER screenshot): from the blocked arcade at the Railroads (522.7,330.6) the building exit is the street door east
  steep     t97o bot4: the stairwell top step (513.25,41.09,355.5) has no link to the floor 0.5 m above it
  stair     t97k bot10: the path up the narrow stair below window spot 679 keeps to its centre column (x 481.75), not the open west edge
NOT covered (needs the game): movement physics, rays / sight, perception, combat, stalls on stairs."""
import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, '..'); sys.path.insert(0, os.path.join(ROOT, 'brainlib'))
import nav, navgraph, spots, lanes, threat
M = os.path.join(ROOT, 'Maps', 'Stalingrad')
class Ctx:
    def __init__(s): s.stats = {}
    def inc(s, k, n=1): s.stats[k] = s.stats.get(k, 0) + n
    def rn(s, k): return s.stats.get(k, 0)   # s8t335: core.Ctx.rn (per-round log caps)
    def log(s, m): pass
def main():
    t0 = time.time(); nv = nav.Nav(os.path.join(M, 'nav_stalingrad.bin')); nv._build_pen(); G = navgraph.NavGraph(os.path.join(M, 'nav_bld.bin'))
    S = spots.Spots(os.path.join(M, 'spots.bin')); spots.attach_doors(S, G, nv); res = []
    def check(name, ok, info): res.append(ok); print(f"{'PASS' if ok else 'FAIL'}  {name:9s} {info}")
    # v49w: t97i bot9's window (516.5,41.78,355.5) was reachable only over the removed 0.5 m stairwell link (no bot ever arrived there in t97i-o) ->
    # now unreachable; the door case uses t97j bot20's window 19662 (entered through its door at (482.25,297.0) in 8.5 s)
    d = spots.door_for(S, G, S.node[19662], 483.0, 298.7)
    check('door', d is not None and 481.5 <= d[1] <= 483.0 and 296.5 <= d[3] <= 298.5, f"door {d and (round(d[1], 2), round(d[3], 2))}")
    ex = {q[0] for dl in S.doors for q in dl}; s = G.nearest(481.0, 40.8, 289.8, 1.5, 1.2); r = G.to_exit(s, exits=ex); q = G.p(r[-1]) if r else None
    check('exit', q is not None and nv.open_k(q[0], q[2], 1) is not None and abs(q[0] - 480.75) + abs(q[2] - 301.25) > 1.0, f"exit {q and (round(q[0], 2), round(q[2], 2))}")
    check('unreach', 15821 in S.bad and 21084 in S.bad and 19662 not in S.bad, f"{len(S.bad)} spots skipped")
    L = lanes.Lanes.__new__(lanes.Lanes); L.nav = nv; L.ctx = Ctx(); kb = nv.open_k(537.2, 394.1)
    p = L._chain(nv.point_field_now(nv.open_k(536, 392)), nv.open_k(496, 356), kb)
    check('lanejoin', p is None or all(nv._los(kb, nv._k(*p[0])) for _ in [0]), f"path {p[:2] if p else p}")
    T = threat.Threat(Ctx(), nv, type('P', (), {'mem': {1: {}, 2: {}}})(), ['Railroads']); g = T._field_gen('Railroads', T._cellcost(bytearray(T.cw * T.ch)))
    try:
        while True: next(g)
    except StopIteration as e: f0 = e.value
    check('threat0', list(f0) == list(nv.field['Railroads']), "zero exposure vs static field")
    st = G.nearest(481.2, 38.0, 283.0, 1.5, 1.2); gs = G.nearest(481.5, 39.48, 281.0, 1.0, 0.6); pp = G.round_corners(G.pull(G.astar(st, gs)))
    mid = [G.p(k) for k in pp[1:-1] if 281.1 < G.p(k)[2] < 282.9]
    check('stair', bool(mid) and all(abs(q[0] - 481.75) < 0.01 for q in mid), f"middle points {[(round(q[0], 2), round(q[2], 2)) for q in mid]}")
    import nav3d
    hp = [G.nearest(x, y, z, 0.2, 0.3) for x, y, z in ((513.50, 40.90, 355.75), (513.25, 41.09, 355.50), (513.75, 41.61, 355.50), (514.00, 41.62, 355.50), (514.25, 41.64, 355.25))]
    c_ = nav3d.hairpin_cut(G, G.nearest(514.0, 40.2, 355.9, 1.0, 1.0), hp, 6)
    check('hairpin', c_ == 2, f"follower list ends after {c_} points (at the switchback corner (513.25,355.5))")
    a_ = G.nearest(513.25, 41.09, 355.5, 0.1, 0.1)
    check('steep', all(abs(G.p(w)[1] - G.p(a_)[1]) <= 0.35 for w in G.nbrs(a_)), f"stairwell top step (513.25,41.09,355.5): {len(G.nbrs(a_))} links, none > 0.35 m up")
    k_ = G.nearest(522.7, 38.5, 330.6, 0.6, 1.5); r_ = G.to_exit(k_, exits=ex) if k_ is not None else None; q_ = G.p(r_[-1]) if r_ else None
    check('arcade', nv.open_k(522.7, 330.6, 1) is None and q_ is not None and q_[0] > 523.5 and nv.open_k(q_[0], q_[2], 1) is not None, f"blocked spawn (522.7,330.6) -> street door {q_ and (round(q_[0], 2), round(q_[2], 2))}")
    print(f"{sum(res)}/{len(res)} passed ({time.time() - t0:.1f} s)"); return 0 if all(res) else 1
if __name__ == '__main__': sys.exit(main())
