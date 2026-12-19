"""ONE look at the unseen test runs, settings fixed beforehand (freeze.json)."""
import sys,json; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from eval3 import *
FZ=json.loads((Path(__file__).parent/'freeze.json').read_text()); SIX=('combined','dbscan','knn','grid','kde','voronoi')
def lasting(R,alerts,sec):
    """real crowding that held >= sec s (gaps <= 3 s bridged): share of cases with an alert within 1.5 m at some moment, and share of their time covered"""
    tr=AlertTracker(on_s=2.,off_s=3.,gap_s=0.,absorb=True); seen=[]
    for i,(f) in enumerate(R['frames']): tr.update(f['t'],reference_hotspots(list(f['truth'].values()),5.,R0))
    tr.finish(R['frames'][-1]['t']); ix={round(f['t'],3):i for i,f in enumerate(R['frames'])}; n=hit=tm=cv=0
    for e in tr.episodes:
        if e.end-e.onset<sec: continue
        c=[any(math.hypot(x-u,y-v)<=1.5 for u,v in alerts[ix[round(t,3)]]) for t,x,y in e.samples if t>=e.onset+2]; n+=1; hit+=any(c); tm+=len(c); cv+=sum(c)
    return [n,hit,tm,cv]
def fin(a):
    p,full=a; import torch; from train import Net,probs; from train2 import H; torch.set_num_threads(2); R=prep(load(p)); nets=[]; out={}; last={}
    for s in torch.load(Path(__file__).parent/'both.pt'): n=Net(H); n.load_state_dict(s); nets.append(n.eval())
    t=time.perf_counter(); Q=probs(nets,R); ms=1000*(time.perf_counter()-t)/len(R['frames'])
    def rec(name,step,on,off):
        A=[]; 
        def st(i,tr):
            if i: A.append([(x.hotspot.x,x.hotspot.y) for x in tr.alerting()])
            return step(i,tr)
        out[name]=run(R,st,on,off); A.append([]); last[name]=lasting(R,A,30)
    rec('learned',netstep(Q,FZ['start'],FZ['keep'],.8),0.,FZ['off'])
    from backend.demo_venue import load_venue; from backend.density import build_method,DEFAULTS; from backend.density_geom import Room
    for m in (SIX if full else ('combined',)):
        M=build_method(m,Room.from_venue(load_venue(R['venue'])),DEFAULTS[m])
        for src in (('on','truth') if full else ('on',)):
            hs=[M.analyze(list(f[src].values()),5.).hotspots for f in R['frames']]; rec(m+('' if src=='on' else ' exact'),lambda i,tr:hs[i],1.,3.)
    if full:
        hc=[]
        for f in R['frames']:
            P=np.array(list(f['on'].values())); 
            if len(P)<4: hc.append([]); continue
            c=1/(1+np.exp(np.clip((np.hypot(P[:,None,0]-P[None,:,0],P[:,None,1]-P[None,:,1])-.62)/.03,-40,40))); c=c.sum(1); k=c>=4.1; hc.append(group(P[k],c[k]) if k.any() else [])
        rec('simple count 4',lambda i,tr:hc[i],1.,1.)
    return Path(p).stem,(R['venue'],R['size']),out,last,ms
if __name__=='__main__':
    full=sys.argv[1]=='test'; F=sorted(map(str,Path('recordings/better2'+sys.argv[1]).glob('*.pkl'))); res=[]
    with ProcessPoolExecutor(4) as ex:
        for r in ex.map(fin,[(p,full) for p in F]): res.append(r)
    (Path(__file__).parent/f'final_{sys.argv[1]}.json').write_text(json.dumps([[a,list(b),c,d,e] for a,b,c,d,e in res]))
    for pre in sorted({r[0].split('@')[0] if '@' in r[0] else '' for r in res}):
        T={}; L={}; ms={}
        for a,k,o,l,m in res:
            if pre and not a.startswith(pre+'@'): continue
            ms.setdefault(k,[]).append(m)
            for c in o: T.setdefault(c,{}); L.setdefault(c,{}); T[c][k]=[x+y for x,y in zip(T[c].get(k,[0]*11),o[c])]; L[c][k]=[x+y for x,y in zip(L[c].get(k,[0]*4),l[c])]
        print('\n#####',pre); table3(T,30)
        for c in L: print('lasting >=30 s: n / alerted % / time covered %',c,[(v[0],round(100*v[1]/max(1,v[0])),round(100*v[3]/max(1,v[2]))) for k,v in sorted(L[c].items())])
        print('ms per update',{f'{k[0][:9]}{k[1]}':round(np.mean(v)) for k,v in sorted(ms.items())})
        if not pre:
            r=np.random.default_rng(0)
            for c in ('learned','combined'):
                for k in sorted(T[c]):
                    X=np.array([o[c] for a,q,o,l,m in res if q==k],float); B=np.array([X[r.integers(0,len(X),len(X))].sum(0) for _ in range(4000)]); z=lambda v:np.percentile(v,[2.5,97.5]).round(0).astype(int).tolist()
                    print('95%',c,k,len(X),'runs caught',z(100*B[:,3]/np.maximum(1,B[:,2])),'false',z(100-100*B[:,1]/np.maximum(1,B[:,0])),'tol',z(100*B[:,6]/np.maximum(1,B[:,0])),'2s',z(100*B[:,5]/np.maximum(1,B[:,4])))
