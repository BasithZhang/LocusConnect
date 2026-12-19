"""Fresh practice runs (seeds 301+, never used anywhere) that keep tag names and the raw UWB fixes, so smoothing can be tested offline."""
import sys,pickle,math,time
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/'scripts')]
from concurrent.futures import ProcessPoolExecutor
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else None
def rec(a):
    out,v,n,seed,minutes,fs=a; p=Path(out)/f'{v}-{n}-{seed}.pkl'
    if p.exists(): return str(p.name)
    import backend.live_crowd as lc
    from backend.demo_venue import load_venue
    from backend.uwb_model import LeapsUwbModel
    from backend.uwb_tracker import DisplayTracker
    from live_sim import TAG_Z,bodies_between_near
    lc.PEOPLE_MAX=max(lc.PEOPLE_MAX,n); V=load_venue(v); C=lc.LiveCrowd(V,people=n,seed=seed,tag_prefix='S'); U=LeapsUwbModel(V.anchors,seed=seed+1); U.set_rate(10)
    T=DisplayTracker(V.width,V.depth,V.obstacles); flight=[]; last={}; fr=[]; fixes={}
    for k in range(1,int(minutes*1200)+1):
        t=round(k*.05,6); ex=C.step(.05); pts=[(x,y) for _,x,y in ex]; due=[i for i,(g,_,_) in enumerate(ex) if U.due(g,t)]
        for i,b in zip(due,bodies_between_near(pts,due,V.anchors)):
            g,x,y=ex[i]; r=U.measure(g,x,y,t,b,z=TAG_Z)
            if r is not None: flight.append(r)
        arr=sorted((r for r in flight if r.t_arrive<=t+1e-9),key=lambda r:r.t_measured); flight=[r for r in flight if r.t_arrive>t+1e-9]
        for r in arr:
            T.add(r.tag,r.x,r.y,r.t_measured); last[r.tag]=t; fixes.setdefault(r.tag,[]).append((r.t_measured,t,r.x,r.y))
        if k%int(round(fs/.05)): continue
        est={}
        for g,tt in list(last.items()):
            if t-tt>60: del last[g]; T.forget(g)
            elif t-tt<=1+1e-9: e=T.estimate(g,t); est[g]=(e[0],e[1])
        fr.append({'t':t,'truth':{g:(x,y) for g,x,y in ex},'on':est})
    p.write_bytes(pickle.dumps({'venue':v,'size':n,'frame_s':fs,'frames':fr,'fixes':fixes})); return p.name
def SEEDS(v,n):
    if sys.argv[2]=='more': return range(317,347) if n in (25,40,150) else []
    if sys.argv[2]=='test': return range(401,421 if n in(25,150) and (v,n)!=('nycu_grid',150) else 411 if v[0]=='c' else 407)
    return list(range(301,317 if n in(25,40,150) else 309))+[351,352,353]
if __name__=='__main__':
    OUT.mkdir(exist_ok=True,parents=True)
    js=[(str(OUT),v,n,s,m,f) for v,ns,m,f in (('nycu_grid',(600,300,450),3,.5),('nycu_festival',(300,150,450),3,.5),('classroom_9x7',(75,60,40,25,50),5,.2)) for n in ns for s in SEEDS(v,n)]
    t0=time.time()
    with ProcessPoolExecutor(9) as ex:
        for r in ex.map(rec,js): print(r,round(time.time()-t0),flush=True)
