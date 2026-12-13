"""v59z128 tools/replayelev.py <replay.ndjson> - MG42 / Browning vehicle and emplacement rounds: shot elevation minus the line to the nearest enemy soldier (+1.0 m) within 3 deg of bearing"""
import json, math, collections, statistics, sys
tm={}; pos={}; seat={}; team={}
res=collections.defaultdict(list)
for l in open(sys.argv[1]):
    o=json.loads(l); k=o['k']
    if k=='o': tm[o['id']]=o['tmpl']
    elif k=='p':
        for r in o['p']: seat[r[0]]=(r[2],r[3]); team[r[0]]=r[1]
    elif k=='s':
        for r in o['o']: pos[r[0]]=(r[1],r[2],r[3])
    elif k=='f':
        tid=tm.get(o['id'],'?')
        if tid.endswith('Soldier') or o['w'] not in ('MG42','Browning'): continue
        pid=o['pid']; p=o['p']; d=o['d']; n=math.sqrt(sum(c*c for c in d)) or 1; d=[c/n for c in d]
        best=None
        for q,(so,root) in seat.items():
            if team.get(q)==team.get(pid) or team.get(q) not in (1,2) or so!=root or not tm.get(so,'').endswith('Soldier'): continue
            ep=pos.get(so)
            if not ep: continue
            v=(ep[0]-p[0],ep[1]-p[1],ep[2]-p[2]); hd=math.hypot(v[0],v[2])
            if hd<3 or hd>120: continue
            ha=abs((math.degrees(math.atan2(v[0],v[2]))-math.degrees(math.atan2(d[0],d[2]))+180)%360-180)
            if ha<3 and (best is None or ha<best[0]): best=(ha,hd,v)
        if not best: continue
        ha,hd,v=best; dh=math.hypot(d[0],d[2])
        res[tid].append(math.degrees(math.atan2(d[1],dh))-math.degrees(math.atan2(v[1]+1.0,hd)))
for k,a in res.items():
    if len(a)>=20:
        a=sorted(a); q=lambda p:a[int(p*(len(a)-1))]
        print(f"{k:12s} n {len(a)} shot minus chest elevation p25 {q(.25):+.1f} median {q(.5):+.1f} p75 {q(.75):+.1f} deg | |err|<1 deg {sum(abs(x)<1 for x in a)/len(a):.0%}")
