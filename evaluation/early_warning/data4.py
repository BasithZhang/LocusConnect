import sys; from pathlib import Path; sys.path.insert(0,str(Path(__file__).parent))
from train2 import *
if __name__=='__main__':
    F=sorted(map(str,Path('recordings/better2').glob('*.pkl'))); tr=[p for p in F if int(Path(p).stem[-3:])<340]; Path('recordings/better2n').mkdir(exist_ok=True)
    with ProcessPoolExecutor(6) as ex: list(ex.map(mk,[(p,r,i) for r in range(NR) for i,p in enumerate(tr)]))
    print('data ok',flush=True)
