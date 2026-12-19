"""Learned crowd detector. For each tag (the focal person): the raw fixes of the last 3 s of that person and of the 9 nearest
people -> P(this person is inside real 5/m2 crowding now). Everything used is causal (fixes that had arrived by t)."""
import sys,pickle,math,time,gc
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/'scripts'),str(Path(__file__).parent)]
import numpy as np
from backend.density import Hotspot
from backend.density_alerts import AlertTracker
from backend.density_geom import distance_to_shape
from backend.density_score import TimeScore,match,reference_hotspots,reference_tracker
R0=1/math.sqrt(math.pi); NB=30; K=9
CR=[('classroom_9x7',25),('classroom_9x7',40),('classroom_9x7',60),('classroom_9x7',75),('nycu_festival',150),('nycu_festival',300),('nycu_grid',300),('nycu_grid',600)]
def load(p):
    d=pickle.loads(Path(p).read_bytes()); fr=d['frames']; tags=sorted(d['fixes']); ix={g:i for i,g in enumerate(tags)}
    nb=int(fr[-1]['t']*10)+3; X=np.full((len(tags),nb,2),np.nan,'f4'); TA=np.full((len(tags),nb),9e9,'f4')
    for g,a in d['fixes'].items():
        a=np.array(a); b=np.round(a[:,0]*10).astype(int); X[ix[g],b]=a[:,2:]; TA[ix[g],b]=a[:,1]
    ref=reference_tracker(); now=[]
    for f in fr:
        ref.update(f['t'],reference_hotspots(list(f['truth'].values()),5.,R0)); now.append([x.hotspot.outline for x in ref.alerting() if x.last_seen==f['t']])
    ref.finish(fr[-1]['t'])
    return dict(venue=d['venue'],size=d['size'],frames=fr,ix=ix,X=X,TA=TA,now=now,eps=ref.episodes,dt=d['frame_s'])
def samples(R,i):
    """Frame i -> candidate tags, their (tracker) positions, inputs (n,1+K,NB+1,2) float16 with NaN = no fix"""
    f=R['frames'][i]; t=f['t']; G=list(f['on'])
    if len(G)<4: return [],None,None
    P=np.array([f['on'][g] for g in G],'f4'); D=np.hypot(P[:,None,0]-P[None,:,0],P[:,None,1]-P[None,:,1]); c=np.flatnonzero((D<1.3).sum(1)>=4)
    if not len(c): return [],None,None
    o=np.argsort(D[c],1)[:,:K+1]
    if o.shape[1]<K+1: o=np.pad(o,((0,0),(0,K+1-o.shape[1])),constant_values=-1)
    b=int(round(t*10)); k=np.arange(b-NB+1,b+1); gi=np.array([R['ix'].get(g,0) for g in G])
    W=np.full((len(G),NB,2),np.nan,'f4'); ok=k>=0; W[:,ok]=np.where(R['TA'][gi][:,k[ok],None]<=t+1e-4,R['X'][gi][:,k[ok]],np.nan)
    W=np.concatenate([W,P[:,None]],1)                       # last slot: the app tracker's estimate
    Z=W[o]-P[c][:,None,None]; Z[o<0]=np.nan; far=np.take_along_axis(D[c],np.maximum(o,0),1)>2.5; Z[far]=np.nan
    return [G[j] for j in c],P[c],np.clip(Z,-4,4).astype('f2')
def labels(R,i,g):
    f=R['frames'][i]; T=f['truth']; o=R['now'][i]
    y=np.array([any(distance_to_shape(*T[q],h)<=.25 for h in o) if q in T else False for q in g],'f4')
    A=np.array(list(T.values())); n=np.array([(np.hypot(*(A-T[q]).T)<=R0).sum() if q in T else 0 for q in g],'f4')
    return y,n
def extract(a):
    p,n,seed=a; r=np.random.default_rng(seed); R=load(p); Z,Y,N=[],[],[]
    for i in range(0,len(R['frames'])):
        g,P,z=samples(R,i)
        if len(g):
            y,c=labels(R,i,g); s=r.random(len(g))<np.where((y>0)|(c>=3),1,.35); s&=r.random(len(g))<(.35 if R['venue'][0]=='c' else 1); Z.append(z[s]); Y.append(y[s]); N.append(c[s])
    if not Z: return None
    Z,Y,N=map(np.concatenate,(Z,Y,N)); j=r.permutation(len(Y))[:n]; return Z[j],Y[j],N[j],R['venue'],R['size']
def group(P,w,link=.8):
    out=[]; left=set(range(len(P)))
    while left:
        s=[left.pop()]; g=[]
        while s:
            i=s.pop(); g.append(i); q=[j for j in left if math.hypot(P[i][0]-P[j][0],P[i][1]-P[j][1])<=link]; left-=set(q); s+=q
        c=np.average(P[g],axis=0,weights=w[g]); out.append(Hotspot(float(c[0]),float(c[1]),len(g),float(w[g].mean()),()))
    return out
def score(R,hot,on,off,gap=.6,absorb=True):
    tr=AlertTracker(on_s=on,off_s=off,gap_s=gap,absorb=absorb); ts=TimeScore()
    for f,h,now in zip(R['frames'],hot,R['now']):
        tr.update(f['t'],h); ts.add([(x.hotspot.x,x.hotspot.y) for x in tr.alerting()],now)
    tr.finish(R['frames'][-1]['t']); H=match(tr.episodes,R['eps']); dl=[max(0,min(tr.episodes[k].start for k in z)-R['eps'][i].onset) for i,z in H.items()]
    return [ts.alert_frames,ts.alert_hits,ts.ref_frames,ts.ref_hits,len(R['eps']),sum(z<=2.0001 for z in dl)]
def show(T,top=20):
    """T: name -> {crowd: summed counts}"""
    rows=[]
    for c,per in T.items():
        f=lambda a:2*a[1]*a[3]/max(1,a[1]*a[2]+a[3]*a[0]); ok=sum(a[3]>=.9*a[2] and a[1]>=.9*a[0] and a[5]>=.9*a[4] for a in per.values())
        rows.append((np.mean([f(a) for k,a in per.items()]),ok,c,' '.join('%3.0f/%2.0f/%3.0f'%(100*a[3]/max(1,a[2]),100-100*a[1]/max(1,a[0]),100*a[5]/max(1,a[4])) for k,a in sorted(per.items()))))
    print('caught/false/within 2 s:',' '.join(f'{v[:4]}.{v[5:9]}{n}' for v,n in sorted(next(iter(T.values())))))
    for r in sorted(rows,reverse=True)[:top]: print('F1 %.3f pass %d  %-34s %s'%r,flush=True)
