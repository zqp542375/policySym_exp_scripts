"""Re-run the two primary group-split seed-11 learned policies, compare saved outputs."""
from pathlib import Path
import tempfile
from concurrent.futures import ProcessPoolExecutor
import torch
import experiment as e

def check():
 with tempfile.TemporaryDirectory() as d:
  cfgs=[c for c in e.CONFIGS if c.name in ('PPO-50','BC-50')]
  tasks=[('group',c,11,d,64,20,'augmented') for c in cfgs]
  with ProcessPoolExecutor(max_workers=2) as ex:list(ex.map(e.run_one,tasks))
  for c in cfgs:
   old=e.HERE/'results_augmented'/'group'/c.name/'seed_11';new=Path(d)/'group'/c.name/'seed_11'
   for f in ('episodes.csv','ranking.csv'):assert (old/f).read_bytes()==(new/f).read_bytes(),(c.name,f)
   a=torch.load(old/'model.pt',map_location='cpu',weights_only=True);b=torch.load(new/'model.pt',map_location='cpu',weights_only=True)
   assert a.keys()==b.keys() and all(torch.equal(a[k],b[k]) for k in a),c.name
   print(c.name,'identical raw episodes, ranking and weight tensors')
if __name__=='__main__':check()
