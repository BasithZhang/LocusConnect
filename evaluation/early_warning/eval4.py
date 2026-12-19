"""Strict score + the one-person-tolerance score. Per alert and frame: n = most true people in a 1 m2 circle (round a person) within 1.5 m.
tolerant false = alert time with n<=3. Base = the same share for an alert dropped on a random person (what chance gives)."""
import sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from nn import *
from concurrent.futures import ProcessPoolExecutor
def prep(R):
    R['C']=[]; b=[0,0]
    for k,f in enumerate(R['frames']):
        A=np.array(list(f['truth'].values())); D=np.hypot(A[:,None,0]-A[None,:,0],A[:,None,1]-A[None,:,1]); c=(D<=R0).sum(1); R['C'].append((A,c))
        if k%5==0: m=np.where(D<=1.5,c[None,:],0).max(1); b[0]+=len(m); b[1]+=int((m<=3).sum())
    R['base']=b; return R
def run(R,step,on,off,gap=.6):
    """step(i, tracker) -> hotspots. Returns alert time, strict hits, ref time, ref caught, events, within 2 s, tolerant-false time, alerts, base n, base false, minutes"""
    tr=AlertTracker(on_s=on,off_s=off,gap_s=gap); ts=TimeScore(); tol=0
    for i,(f,now) in enumerate(zip(R['frames'],R['now'])):
        tr.update(f['t'],step(i,tr)); a=[(x.hotspot.x,x.hotspot.y) for x in tr.alerting()]; ts.add(a,now); A,c=R['C'][i]
        for u in a:
            s=np.hypot(*(A-u).T)<=1.5; tol+=not(s.any() and c[s].max()>=4)
    tr.finish(R['frames'][-1]['t']); M=match(tr.episodes,R['eps']); dl=[max(0,min(tr.episodes[k].start for k in z)-R['eps'][i].onset) for i,z in M.items()]
    return [ts.alert_frames,ts.alert_hits,ts.ref_frames,ts.ref_hits,len(R['eps']),sum(z<=2.0001 for z in dl),tol,len(tr.episodes),*R['base'],R['frames'][-1]['t']/60]
def netstep(Q,a,b,link):
    from train2 import group3
    def s(i,tr):
        P,q=Q[i]; k=q>=b
        if not k.any(): return []
        act=[(x.hotspot.x,x.hotspot.y) for x in tr.alerting()]
        return [g for g,m in group3(P[k],q[k],link) if m>=a or any(math.hypot(g.x-u,g.y-v)<=1.5 for u,v in act)]
    return s
def cells(a):
    return dict(caught=100*a[3]/max(1,a[2]),false=100-100*a[1]/max(1,a[0]),in2=100*a[5]/max(1,a[4]),tol=100*a[6]/max(1,a[0]),base=100*a[9]/max(1,a[8]),permin=a[7]/a[10],events=a[4])
def table3(T,top=30,only=None):
    K=sorted(next(iter(T.values()))); print('caught / false strict / false tolerant / within 2 s:',[f'{v[:4]}.{v[5:9]}{n}' for v,n in K]); B=[cells(next(iter(T.values()))[k]) for k in K]; print('events',[c['events'] for c in B],'random-alert tolerant false',[round(c['base']) for c in B]); rows=[]
    for n,per in T.items():
        C=[cells(per[k]) for k in K]; st=sum(c['caught']>=90 and c['false']<=10 and c['in2']>=90 for c in C); to=sum(c['caught']>=90 and c['tol']<=10 and c['in2']>=90 for c in C)
        f=np.mean([2*per[k][1]*per[k][3]/max(1,per[k][1]*per[k][2]+per[k][3]*per[k][0]) for k in K]); short=sum(max(0,90-c['caught'])+max(0,c['tol']-10)+max(0,90-c['in2']) for c in C)
        rows.append((to,-short,n,st,f,' '.join('%3.0f/%2.0f/%2.0f/%3.0f'%(c['caught'],c['false'],c['tol'],c['in2']) for c in C),round(np.mean([c['permin'] for c in C]),1)))
    for r in sorted(rows,reverse=True)[:top]: print('tol-pass %d strict-pass %d F1 %.3f short %4.0f %-38s %s  alerts/min %s'%(r[0],r[3],r[4],-r[1],r[2],r[5],r[6]),flush=True)
def ev3(a):
    p,pts,cf,meths=a; import torch; from train import Net,probs; from train2 import H; torch.set_num_threads(2); R=prep(load(p)); out={}
    for lab,pt in pts.items():
        nets=[]
        for s in torch.load(pt): n=Net(H); n.load_state_dict(s); nets.append(n.eval())
        Q=probs(nets,R)
        for c in cf: out['%s %s/%s off%s'%(lab,c[0],c[1],c[3])]=run(R,netstep(Q,c[0],c[1],c[2]),0.,c[3])
    from backend.demo_venue import load_venue; from backend.density import build_method,DEFAULTS; from backend.density_geom import Room
    for m in meths:
        M=build_method(m,Room.from_venue(load_venue(R['venue'])),DEFAULTS[m]); hs=[M.analyze(list(f['on'].values()),5.).hotspots for f in R['frames']]; out[f'app {m}']=run(R,lambda i,tr:hs[i],1.,3.)
        if m=='combined':
            h4=[M.analyze(list(f['on'].values()),4.).hotspots for f in R['frames']]; out['combined, alarm set at 4']=run(R,lambda i,tr:h4[i],1.,3.); out['combined, alarm set at 4, 0.5 s']=run(R,lambda i,tr:h4[i],.4,3.); out['combined 0.5 s wait']=run(R,lambda i,tr:hs[i],.4,3.)
    for nn_,on in ((5,1.),(4,1.),(4,1.5)):
        hc=[reference_hotspots(list(f['on'].values()),nn_-1e-6,R0) for f in R['frames']]; out[f'circle count {nn_}, {on} s']=run(R,lambda i,tr:hc[i],on,1.)
    return p,(R['venue'],R['size']),out
def go(files,pts,cf,meths=('combined',),n=3):
    T={}; per=[]
    with ProcessPoolExecutor(n) as ex:
        for p,k,o in ex.map(ev3,[(p,pts,cf,meths) for p in files]):
            per.append((p,k,o))
            for c,s in o.items(): T.setdefault(c,{}); T[c][k]=[x+y for x,y in zip(T[c].get(k,[0]*11),s)]
    return T,per
if __name__=='__main__':
    import json; pts=dict(z.split('=',1) for z in sys.argv[1:]); CF=[(a,b,.8,o) for a in (.15,.2,.3,.4,.5,.6,.7) for b in (.05,.1,.2,.3,.4,.5) if b<=a for o in (0.,1.,2.,3.)]
    T,per=go([str(p) for p in sorted(Path('recordings/better2').glob('*.pkl')) if int(p.stem[-3:])>=340],pts,CF); table3(T,45); print(); table3({k:v for k,v in T.items() if 'net' not in k}); print('best strict F1'); 
    f=lambda per:np.mean([2*a[1]*a[3]/max(1,a[1]*a[2]+a[3]*a[0]) for a in per.values()]); b=sorted(T,key=lambda n:-f(T[n]))[:8]; table3({n:T[n] for n in b})
