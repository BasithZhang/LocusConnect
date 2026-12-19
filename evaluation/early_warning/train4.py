"""Stronger detector: every walk seen under 4 different noise draws, larger net, 3 nets averaged; alert starts at P>=a and is kept while P>=b."""
import sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from resim import *
from concurrent.futures import ProcessPoolExecutor
H=192; NR=4
def mk(a):
    p,rd,sd=a; o=Path('recordings/better2n')/f'{Path(p).stem}-r{rd}.npz'
    if o.exists(): return
    if rd:
        d=resim(pickle.loads(Path(p).read_bytes()),'today',1000*rd+sd); q=o.with_suffix(f'.tmp'); q.write_bytes(pickle.dumps(d)); r=extract((q,4000,sd)); q.unlink()
    else: r=extract((p,4000,sd))
    if r: np.savez(o,Z=r[0],Y=r[1],N=r[2],c=f'{r[3]}-{r[4]}')
def hyst(R,Q,a,b,link,off,on=0.):
    tr=AlertTracker(on_s=on,off_s=off,gap_s=.6); ts=TimeScore()
    for f,(P,q),now in zip(R['frames'],Q,R['now']):
        s=q>=b; h=[]
        if s.any():
            act=[(x.hotspot.x,x.hotspot.y) for x in tr.alerting()]; h=[g for g in group3(P[s],q[s],link) if g[1]>=a or any(math.hypot(g[0].x-u,g[0].y-v)<=1.5 for u,v in act)]; h=[g[0] for g in h]
        tr.update(f['t'],h); ts.add([(x.hotspot.x,x.hotspot.y) for x in tr.alerting()],now)
    tr.finish(R['frames'][-1]['t']); M=match(tr.episodes,R['eps']); dl=[max(0,min(tr.episodes[k].start for k in z)-R['eps'][i].onset) for i,z in M.items()]
    return [ts.alert_frames,ts.alert_hits,ts.ref_frames,ts.ref_hits,len(R['eps']),sum(z<=2.0001 for z in dl)]
def group3(P,w,link):
    out=[]; left=set(range(len(P)))
    while left:
        s=[left.pop()]; g=[]
        while s:
            i=s.pop(); g.append(i); q=[j for j in left if math.hypot(P[i][0]-P[j][0],P[i][1]-P[j][1])<=link]; left-=set(q); s+=q
        c=np.average(P[g],axis=0,weights=w[g]); out.append((Hotspot(float(c[0]),float(c[1]),len(g),float(w[g].mean()),()),float(w[g].max())))
    return out
CF=[(a,b,l,o) for a in (.2,.3,.4,.5,.6) for b in (.1,.2,.3,.4) if b<a for l in (.8,) for o in (0.,.6,1.)]+[(a,a,.8,o) for a in (.2,.3,.4,.5) for o in (0.,.6)]
def ev(a):
    p,pt,cf=a; import torch; from train import Net,probs; torch.set_num_threads(2); nets=[]
    for s in torch.load(pt): n=Net(H); n.load_state_dict(s); nets.append(n.eval())
    R=load(p); Q=probs(nets,R); out={'net start%s keep%s off%s'%(c[0],c[1],c[3]):hyst(R,Q,*c) for c in cf}
    from backend.demo_venue import load_venue; from backend.density import build_method,DEFAULTS; from backend.density_geom import Room
    for m in ('combined','dbscan','knn','grid','kde','voronoi') if len(cf)<9 else ('combined',):
        M=build_method(m,Room.from_venue(load_venue(R['venue'])),DEFAULTS[m]); hs=[M.analyze(list(f['on'].values()),5.).hotspots for f in R['frames']]; out[f'app {m} 1/3']=score(R,hs,1.,3.)
    hs=[reference_hotspots(list(f['on'].values()),5-1e-6,R0) for f in R['frames']]; out['circle 1/1']=score(R,hs,1.,1.)
    if len(cf)<9: Path(str(p)+'.probs').write_bytes(pickle.dumps(Q))
    return (R['venue'],R['size']),out
def evalall(files,pt,cf=CF,n=3,top=30):
    T={}; per=[]
    with ProcessPoolExecutor(n) as ex:
        for p,(k,o) in zip(files,ex.map(ev,[(p,pt,cf) for p in files])):
            per.append((p,k,o))
            for c,s in o.items(): T.setdefault(c,{}); T[c][k]=[x+y for x,y in zip(T[c].get(k,[0]*6),s)]
    show(T,top); print(); show({k:v for k,v in T.items() if not k.startswith('net')}); return T,per
if __name__=='__main__':
    import torch; from train import Net,tn
    D=Path('recordings/better2'); O=Path('recordings/better2n'); O.mkdir(exist_ok=True); F=sorted(map(str,D.glob('*.pkl'))); V=('351','352','353'); tr=[p for p in F if int(Path(p).stem[-3:])<340]; pt=sys.argv[1]
    t0=time.time()
    with ProcessPoolExecutor(5) as ex: list(ex.map(mk,[(p,r,i) for r in range(NR) for i,p in enumerate(tr)]))
    print('data',round(time.time()-t0),'s',flush=True); torch.set_num_threads(8)
    def ds(r):
        q=[np.load(x) for x in sorted(O.glob(f'*-r{r}.npz'))]; c=[str(x['c']) for x in q]; y=[x['Y'] for x in q]; n={}
        for a,b in zip(c,y): n[a]=n.get(a,0)+len(b)
        W=np.concatenate([np.full(len(b),1/n[a],'f4') for a,b in zip(c,y)]); return np.concatenate([x['Z'] for x in q]),np.concatenate(y),np.concatenate([x['N'] for x in q]),W/W.mean()
    S=[]; EP=16; bs=1024; nets=[]
    for s in range(3): torch.manual_seed(s); nets.append(Net(H))
    ops=[torch.optim.AdamW(n.parameters(),2e-3,weight_decay=1e-2) for n in nets]; m=len(ds(0)[1])//bs; sch=[torch.optim.lr_scheduler.OneCycleLR(o,2e-3,total_steps=int(EP*(m+20))) for o in ops]
    for e in range(EP):
        Z,Y,N,W=ds(e%NR); Yc=((N>=5)|(Y>0)).astype('f4'); W=W*np.where(Yc>0,1.,np.where(N==4,.1,1.)).astype('f4'); Y=Yc; L=[0]*3; c=0; t1=time.time()
        for k,(n,o,sc) in enumerate(zip(nets,ops,sch)):
            pm=np.random.default_rng(e*10+k).permutation(len(Y))
            for j in range(0,len(Y)-bs+1,bs):
                i=np.sort(pm[j:j+bs]); z=torch.from_numpy(Z[i].astype('f4')); a=torch.rand(bs)*6.2832; ca,sa=torch.cos(a)[:,None,None],torch.sin(a)[:,None,None]; x=z[...,0]*torch.where(torch.rand(bs)<.5,-1.,1.)[:,None,None]; y=z[...,1]
                q,=n(torch.stack([x*ca-y*sa,x*sa+y*ca],-1)); w=torch.from_numpy(W[i]); l=(w*tn.functional.binary_cross_entropy_with_logits(q[:,0],torch.from_numpy(Y[i]),reduction='none')).mean(); l2=l+.1*(w*tn.functional.smooth_l1_loss(q[:,1],torch.from_numpy(N[i])-3,reduction='none')).mean()
                o.zero_grad(); l2.backward(); tn.utils.clip_grad_norm_(n.parameters(),1.); o.step(); sc.step(); L[k]+=l.item()*bs/len(Y)
        print('epoch',e,[round(v,4) for v in L],round(time.time()-t1),'s',flush=True); del Z,Y,N,W; gc.collect()
    torch.save([n.state_dict() for n in nets],pt); del nets,ops
    pass
