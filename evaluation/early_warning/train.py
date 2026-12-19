import sys,time; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from nn import *
import torch,torch.nn as tn
from concurrent.futures import ProcessPoolExecutor
class Net(tn.Module):
    def __init__(s,h=128):
        super().__init__(); d=(NB+1)*3; s.e=tn.Sequential(tn.Linear(2*d+(NB+1)*2,256),tn.GELU(),tn.Linear(256,h),tn.GELU(),tn.Linear(h,h),tn.GELU()); s.pair=tn.Linear(h,1)
        s.o=tn.Sequential(tn.Linear(2*h,h),tn.GELU(),tn.Linear(h,64),tn.GELU(),tn.Linear(64,2))
    def forward(s,z):                                        # z (n,1+K,NB+1,2) with NaN
        m=torch.isfinite(z[...,:1]); z=torch.where(m,z,torch.zeros((),dtype=z.dtype)); m=m.float(); pres=m[:,:,-1:,0]
        w=torch.cat([z,m],-1).flatten(2); f=w[:,:1].expand(-1,w.shape[1],-1); rel=((z-z[:,:1])*m*m[:,:1]).flatten(2)
        h=s.e(torch.cat([w,f,rel],-1))*pres; q=torch.sigmoid(s.pair(h))*pres
        return s.o(torch.cat([h.sum(1)/4,(h*q).sum(1)/4],-1)),
def fit(Z,Y,N,W,seed=0,ep=8,bs=1024,lr=1.5e-3):
    torch.manual_seed(seed); net=Net(); opt=torch.optim.AdamW(net.parameters(),lr,weight_decay=1e-2); n=len(Y); tot=ep*(n//bs); k=0
    sch=torch.optim.lr_scheduler.OneCycleLR(opt,lr,total_steps=tot+1); Y=torch.from_numpy(Y); N=torch.from_numpy(N); W=torch.from_numpy(W)
    for e in range(ep):
        o=torch.randperm(n).numpy(); L=0; t0=time.time()
        for s in range(0,n-bs+1,bs):
            i=np.sort(o[s:s+bs]); z=torch.from_numpy(Z[i].astype('f4')); a=torch.rand(len(i))*6.2832; c,d=torch.cos(a),torch.sin(a); fl=torch.where(torch.rand(len(i))<.5,-1.,1.)
            x=z[...,0]*fl[:,None,None]; y=z[...,1]; z=torch.stack([x*c[:,None,None]-y*d[:,None,None],x*d[:,None,None]+y*c[:,None,None]],-1)
            p,=net(z); l=(W[i]*tn.functional.binary_cross_entropy_with_logits(p[:,0],Y[i],reduction='none')).mean()+.1*(W[i]*tn.functional.smooth_l1_loss(p[:,1],N[i]-3,reduction='none')).mean()
            opt.zero_grad(); l.backward(); tn.utils.clip_grad_norm_(net.parameters(),1.); opt.step(); sch.step(); L+=l.item()
        print(' epoch',e,round(L/(n//bs),4),round(time.time()-t0),'s',flush=True)
    return net.eval()
def probs(nets,R):
    out=[]
    with torch.no_grad():
        for i in range(len(R['frames'])):
            g,P,z=samples(R,i)
            if not len(g): out.append((np.zeros((0,2)),np.zeros(0))); continue
            z=torch.from_numpy(z.astype('f4')); out.append((P,np.mean([torch.sigmoid(n(z)[0][:,0]).numpy() for n in nets],0)))
    return out
if __name__=='__main__':
    torch.set_num_threads(8); D=Path('recordings/better2'); val=('351','352','353'); files=[str(p) for p in sorted(D.glob('*.pkl'))]; n_each=int(sys.argv[1]); out=sys.argv[2]
    tr=[p for p in files if Path(p).stem[-3:] not in val]; A=[]
    with ProcessPoolExecutor(3) as ex:
        for q in ex.map(extract,[(p,n_each,i) for i,p in enumerate(tr)]):
            if q: A.append(q)
    cnt={}
    for q in A: cnt[q[3:]]=cnt.get(q[3:],0)+len(q[1])
    W=np.concatenate([np.full(len(q[1]),1/cnt[q[3:]],'f4') for q in A]); W/=W.mean(); Z=np.concatenate([q[0] for q in A]); Y=np.concatenate([q[1] for q in A]); N=np.concatenate([q[2] for q in A]); del A; gc.collect()
    print('samples',len(Y),'crowded',Y.mean().round(3),Z.nbytes>>20,'MB',cnt,flush=True)
    nets=[fit(Z,Y,N,W,s) for s in range(int(sys.argv[3]))]; torch.save([n.state_dict() for n in nets],out); del Z; gc.collect()
    from evalnn import evaluate; evaluate(nets,[p for p in files if Path(p).stem[-3:] in val])
