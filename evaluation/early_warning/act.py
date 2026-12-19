"""Descriptive, same frozen settings. Act = an alert at least 30 s old: share of that time with real crowding (strict) / 4+ people (tolerant). Simple rule under worse noise."""
from final import *
def sh(P):
    if len(P)<4: return []
    c=1/(1+np.exp(np.clip((np.hypot(P[:,None,0]-P[None,:,0],P[:,None,1]-P[None,:,1])-.62)/.03,-40,40))); c=c.sum(1); k=c>=4.1; return group(P[k],c[k]) if k.any() else []
def a1(a):
    p,t=a; import torch; torch.set_num_threads(2); R=prep(load(p)); out={}; act={}; hc=[sh(np.array(list(f['on'].values()))) for f in R['frames']]; out['simple']=run(R,lambda i,tr:hc[i],1.,1.)
    if t:
        from train import Net,probs; from train2 import H
        nets=[]
        for s in torch.load(Path(__file__).parent/'both.pt'): n=Net(H); n.load_state_dict(s); nets.append(n.eval())
        Q=probs(nets,R)
        from backend.demo_venue import load_venue; from backend.density import build_method,DEFAULTS; from backend.density_geom import Room
        M=build_method('combined',Room.from_venue(load_venue(R['venue'])),DEFAULTS['combined']); hs=[M.analyze(list(f['on'].values()),5.).hotspots for f in R['frames']]
        for nme,st,on,off in (('learned',netstep(Q,.55,.5,.8),0.,1.6),('combined',lambda i,tr:hs[i],1.,3.),('simple',lambda i,tr:hc[i],1.,1.)):
            tr=AlertTracker(on_s=on,off_s=off,gap_s=.6); c=[0,0,0]
            for i,(f,now) in enumerate(zip(R['frames'],R['now'])):
                tr.update(f['t'],st(i,tr)); A,n=R['C'][i]
                for x in tr.alerting():
                    if f['t']-x.episode.start<30: continue
                    u=(x.hotspot.x,x.hotspot.y); s=np.hypot(*(A-u).T)<=1.5; c[0]+=1; c[1]+=any(distance_to_shape(*u,o)<=1.5 for o in now); c[2]+=bool(s.any() and n[s].max()>=4)
            act[nme]=c
    return Path(p).stem,(R['venue'],R['size']),out,act
if __name__=='__main__':
    J=[(str(p),1) for p in sorted(Path('recordings/better2test').glob('*.pkl'))]+[(str(p),0) for p in sorted(Path('recordings/better2noisy').glob('*.pkl'))]; A={}; T={}
    with ProcessPoolExecutor(4) as ex:
        for s,k,o,a in ex.map(a1,J):
            for n,c in a.items(): q=A.setdefault(n,{}).setdefault(k,[0]*3); A[n][k]=[x+y for x,y in zip(q,c)]
            m=s.split('@')[0] if '@' in s else 'test'; q=T.setdefault(m,{}).setdefault('simple',{}); q[k]=[x+y for x,y in zip(q.get(k,[0]*11),o['simple'])]
    for m in T: print('##',m); table3(T[m])
    for n in A: print('ACT strict% / 4+%',n,[(f'{k[0][:9]}{k[1]}',c[0],round(100*c[1]/max(1,c[0])),round(100*c[2]/max(1,c[0]))) for k,c in sorted(A[n].items())])
    d=json.loads((Path(__file__).parent/'final_test.json').read_text()); 
    for n in ('learned','simple count 4','combined'):
        U={}
        for s,k,o,l,ms in d: U[tuple(k)]=[x+y for x,y in zip(U.get(tuple(k),[0]*11),o[n])]
        print(n,{f'{k[0][:9]}{k[1]}':[round(cells(v)[z],1) for z in('caught','false','tol','in2','permin')] for k,v in sorted(U.items())})
