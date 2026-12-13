import sys, time, types, math
sys.path.insert(0, "/home/claude/w")
import brainlib.nav as navmod
from brainlib import commander as CM
t0=time.time(); NAV = navmod.load("/tmp/claude-0/iwo", level="Iwo_Jima", links=True); print("nav", round(time.time()-t0,1), "s", {k:(round(v[0]),round(v[1])) for k,v in NAV.cps.items()})
print("dist sand from Big:", NAV.dist("sandBase_Cpoint", 1102, 918))
class Ctx:
    def __init__(s): s.bots={}; s.plan={}; s.stats={}; s.logs=[]; s.cp_only={"sandBase_Cpoint": 2}
    def inc(s,k,n=1): s.stats[k]=s.stats.get(k,0)+n
    def rn(s,k): return s.stats.get(k,0)   # s8t335: core.Ctx.rn (per-round log caps)
    def log(s,m): s.logs.append(m)
    def send(s,m): pass
def run(own, foes, label):
    ctx=Ctx(); team={}
    import random; R=random.Random(3)
    jp_spawns=[NAV.cps[c][:2] for c in ("TopBASE_Cpoint","BigBASE_Cpoint","BUNKERS_Cpoint","midbase_suribashibottom")]
    us_spawns=[(294,965),(466,762),(528,758),(625,752),(774,644)] + ([NAV.cps["sandBase_Cpoint"][:2]] if own["sandBase_Cpoint"]==2 else [])
    for i in range(32):
        x,z=jp_spawns[i%4]; ctx.bots[i]=dict(kind=2,x=x+R.uniform(-15,15),z=z+R.uniform(-15,15),y=10,seated=0); team[i]=1
    for i in range(32,64):
        x,z=us_spawns[i%len(us_spawns)]; ctx.bots[i]=dict(kind=2,x=x+R.uniform(-5,5),z=z+R.uniform(-5,5),y=10,seated=0); team[i]=2
    hits=types.SimpleNamespace(team=team); health=types.SimpleNamespace(dead=lambda i: False)
    cps=types.SimpleNamespace(owned_by=lambda c: own[c]); ab=types.SimpleNamespace(controlled=lambda i: True)
    perc=types.SimpleNamespace(mem={1:{("e",k):(x,0,z,time.time(),"v") for k,(x,z) in enumerate(foes.get(1,[]))},2:{("e",k):(x,0,z,time.time(),"v") for k,(x,z) in enumerate(foes.get(2,[]))}})
    groups={1:dict(team=1,ok=1,pts=[(x,0,z) for x,z in jp_spawns]),2:dict(team=2,ok=1,pts=[(x,0,z) for x,z in us_spawns])}
    cm=CM.Commander(ctx,hits,health,cps,NAV,perc,None,None,ab,types.SimpleNamespace(team=2),lambda: tuple(NAV.cps),lambda m: None,chat_on=False)
    cm.spawnsel=types.SimpleNamespace(groups=groups)
    now=time.time(); cm.tick(now)
    print("==",label)
    for l in ctx.logs:
        if l.startswith("CMD t") and "picture" not in l: print("  ",l[:200])
run({"TopBASE_Cpoint":1,"BigBASE_Cpoint":1,"BUNKERS_Cpoint":1,"midbase_suribashibottom":1,"sandBase_Cpoint":0},{}, "start: sand neutral")
run({"TopBASE_Cpoint":1,"BigBASE_Cpoint":1,"BUNKERS_Cpoint":1,"midbase_suribashibottom":1,"sandBase_Cpoint":2},{1:[(820,1080)]*27,2:[(860,1150)]*4}, "US holds sand, 8 US near sand, 4 JP near bunkers")
