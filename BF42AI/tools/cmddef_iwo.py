import sys, time, types, math
sys.path.insert(0, "/home/claude/w")
import brainlib.nav as navmod
from brainlib import commander as CM
from brainlib.vnav import VNav
NAV = navmod.load("/tmp/claude-0/iwo", level="Iwo_Jima", links=True)
vn = VNav("/mnt/user-data/uploads/BF42AI/Maps/Iwo_Jima/vnav.bin")
print("heights: sand", round(vn.height(818,1076)), "ridge(910,1063)", round(vn.height(910,1063)), "bunkers", round(vn.height(889,1137)), "midbase", round(vn.height(866,1217)), "top", round(vn.height(653,1421)))
ctx=types.SimpleNamespace(bots={},plan={},stats={},inc=lambda *a: None,log=print,send=lambda m: None,cp_only={'sandBase_Cpoint':2})
now=time.time()
for label, foes in (("US at the beach", [(800,1050),(805,1060),(790,1040),(812,1070)]), ("US near bunkers", [(870,1110),(860,1100)]), ("no contact", [])):
    perc=types.SimpleNamespace(mem={1:{("e",k):(x,0,z,now,"v") for k,(x,z) in enumerate(foes)},2:{}})
    cm=CM.Commander(ctx,types.SimpleNamespace(team={}),types.SimpleNamespace(dead=lambda i:False),types.SimpleNamespace(owned_by=lambda c:1),NAV,perc,None,types.SimpleNamespace(vn=vn),types.SimpleNamespace(controlled=lambda i:True),None,lambda: tuple(NAV.cps),lambda m:None,chat_on=False)
    cm.pic={1:{"sandBase_Cpoint":dict(owner=2,x=818,z=1076)}}
    cm.spawnsel=types.SimpleNamespace(groups={2:dict(team=2,ok=1,pts=[(466,0,762),(528,0,758)])})
    print("==", label)
    for cp in ("BUNKERS_Cpoint","midbase_suribashibottom","TopBASE_Cpoint","BigBASE_Cpoint"):
        t0=time.time(); ps=cm.positions(1,cp,now); c=NAV.cps[cp]
        print("  ", cp, f"({(time.time()-t0)*1000:.0f} ms)")
        for a in ps: print("      ", f"({a[0]:.0f},{a[1]:.0f}) y {a[2]:.0f}, {math.hypot(a[0]-c[0],a[1]-c[1]):.0f} m from point: {a[4]}")
