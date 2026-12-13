"""v59z128 tools/replayhits.py <replay.ndjson> ... - soldier hp drops attributed to the nearest round (ray within 1.5 m, 0.6 s before) per vehicle / weapon"""
import json,math,collections,sys
def run(fn):
    tm={}; pos={}; hp={}; recent=collections.deque(); out=collections.Counter(); shots=collections.Counter()
    for l in open(fn):
        o=json.loads(l); k=o['k']; t=o.get('t',0)
        if k=='o': tm[o['id']]=o['tmpl']
        elif k=='s':
            for r in o['o']: pos[r[0]]=(r[1],r[2],r[3])
        elif k=='f':
            w=tm.get(o['id'],'?')+':'+o['w']; shots[w]+=1
            p=o['p']; d=o['d']; n=math.sqrt(sum(c*c for c in d)) or 1
            recent.append((t,w,p,[c/n for c in d]))
            while recent and recent[0][0]<t-0.6: recent.popleft()
        elif k=='a':
            for r in o['a']:
                oid,h=r[0],r[1]; old=hp.get(oid); hp[oid]=h
                if old is None or h>=old or not tm.get(oid,'').endswith('Soldier'): continue
                ep=pos.get(oid)
                if not ep: continue
                best=None
                for (ts,w,p,d) in recent:
                    if ts<t-0.6: continue
                    c=(ep[0]-p[0],ep[1]+1.0-p[1],ep[2]-p[2]); a=sum(c[i]*d[i] for i in range(3))
                    if a<0.5 or a>400: continue
                    m=math.sqrt(max(0,sum(x*x for x in c)-a*a))
                    if m<1.5 and (best is None or m<best[0]): best=(m,w)
                out[best[1] if best else 'unattributed']+=1
    return out,shots
for fn in sys.argv[1:]:
    out,shots=run(fn); print('==',fn.split('/')[-1])
    for w,c in out.most_common(25):
        if any(x in w for x in ('Sherman','PanzerIV','LVT','Schwimm','R75','Stationary','Flak','unattrib')): print(f'  {w:40s} soldier hits {c:4d} / rounds {shots.get(w,0)}')
