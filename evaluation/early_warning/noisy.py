"""Test walks again with a worse kit than the one trained on."""
import sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from resim import *
MODES['jitter50']=dict(sigma_slow=.0576*1.5,sigma_white=.07*1.5); MODES['jitter100']=dict(sigma_slow=.0576*2,sigma_white=.07*2); MODES['worse']=dict(sigma_slow=.0576*1.5,sigma_white=.07*1.5,p_outlier=.18,burst_per_s=.545)
def mk1(a):
    p,m=a; o=Path('recordings/better2noisy')/f'{m}@{Path(p).stem}.pkl'
    if not o.exists(): o.write_bytes(pickle.dumps(resim(pickle.loads(Path(p).read_bytes()),m,int(Path(p).stem[-3:])+7000)))
if __name__=='__main__':
    from concurrent.futures import ProcessPoolExecutor
    Path('recordings/better2noisy').mkdir(exist_ok=True); F=[p for p in Path('recordings/better2test').glob('*.pkl') if int(p.stem[-3:])<405 and p.stem.split('-')[1] in('40','60','75','300','600')]
    with ProcessPoolExecutor(6) as ex: list(ex.map(mk1,[(str(p),m) for m in ('jitter50','jitter100','worse') for p in F]))
    print('ok',len(F))
