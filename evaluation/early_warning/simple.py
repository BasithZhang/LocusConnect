"""Simple rule search on practice runs: a soft head count in a circle (a neighbour near the edge counts as a part) >= theta, plus timers."""
import sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from eval3 import *
GR=[(r,w,th) for r in (.564,.62,.7) for w in (.03,.1,.16) for th in (3.5,3.8,4.1,4.4,4.8)]; TI=[(1.,0.),(1.,1.),(1.4,.0),(1.4,.6),(1.4,1.2),(1.8,.6),(1.8,1.2)]
def soft(P,r,w):
    D=np.hypot(P[:,None,0]-P[None,:,0],P[:,None,1]-P[None,:,1]); return (1/(1+np.exp(np.clip((D-r)/w,-40,40)))).sum(1)/(1/(1+math.exp(-r/w)))**0
def one(p):
    R=prep(load(p)); out={}
    for r,w,th in GR:
        hs=[]
        for f in R['frames']:
            P=np.array(list(f['on'].values()))
            if len(P)<4: hs.append([]); continue
            c=soft(P,r,w); k=c>=th; hs.append(group(P[k],c[k]) if k.any() else [])
        for on,off in TI: out[f'soft r{r} w{w} n{th} {on}/{off}']=run(R,lambda i,tr:hs[i],on,off)
    return (R['venue'],R['size']),out
if __name__=='__main__':
    F=[str(p) for p in sorted(Path('recordings/better2').glob('*.pkl')) if p.stem[-3:] in('351','352','353','301','302') or (p.stem[-3:]<'309' and p.stem.split('-')[1] in('25','150'))]; T={}
    with ProcessPoolExecutor(7) as ex:
        for k,o in ex.map(one,F):
            for c,s in o.items(): T.setdefault(c,{}); T[c][k]=[x+y for x,y in zip(T[c].get(k,[0]*11),s)]
    table3(T,25)
