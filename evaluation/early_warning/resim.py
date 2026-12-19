"""Same walks, new UWB noise: replay a recorded run's true positions through LeapsUwbModel + DisplayTracker. Modes change the kit."""
import sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from nn import *
from dataclasses import replace
MODES={'today':{},'no jumps':dict(p_outlier=0.,outlier_per_body=0.),'no jumps, no gaps':dict(p_outlier=0.,outlier_per_body=0.,p_drop=0.,burst_per_s=0.)}
for s in (.5,.25): MODES[f'no jumps, no gaps, jitter x{s}']=dict(MODES['no jumps, no gaps'],sigma_slow=.0576*s,sigma_white=.07*s)
def resim(d,mode,seed):
    from backend.demo_venue import load_venue
    from backend.uwb_model import LeapsUwbModel
    from backend.uwb_tracker import DisplayTracker
    from live_sim import bodies_between_near
    V=load_venue(d['venue']); fr=d['frames']; U=LeapsUwbModel(V.anchors,seed=seed); U.params=replace(U.params,**MODES[mode]); T=DisplayTracker(V.width,V.depth,V.obstacles)
    fixes={}; last={}; out=[]; fl=[]; prev=fr[0]; r=U.rng; phase={g:r.random()*.05 for g in fr[0]['truth']}
    sub=int(round(d['frame_s']/.1))
    for f in fr[1:]:
        G=[g for g in f['truth'] if g in prev['truth']]; P0=np.array([prev['truth'][g] for g in G]); P1=np.array([f['truth'][g] for g in G]); B=bodies_between_near([tuple(p) for p in P1],list(range(len(G))),V.anchors)
        for k in range(1,sub+1):
            t=round(prev['t']+k*.1-.05,6); Q=P0+(P1-P0)*((t-prev['t'])/d['frame_s'])
            for g,(x,y),b in zip(G,Q.tolist(),B):
                q=U.measure(g,x,y,t,b)
                if q is not None: fl.append(q)
        fl.sort(key=lambda q:q.t_measured); rest=[]
        for q in fl:
            if q.t_arrive<=f['t']+1e-9: T.add(q.tag,q.x,q.y,q.t_measured); last[q.tag]=f['t']; fixes.setdefault(q.tag,[]).append((q.t_measured,q.t_arrive,q.x,q.y))
            else: rest.append(q)
        fl=rest; est={}
        for g,tt in list(last.items()):
            if f['t']-tt>60: del last[g]; T.forget(g)
            elif f['t']-tt<=1+1e-9: e=T.estimate(g,f['t']); est[g]=(e[0],e[1])
        out.append({'t':f['t'],'truth':f['truth'],'on':est}); prev=f
    return dict(d,frames=out,fixes=fixes)
