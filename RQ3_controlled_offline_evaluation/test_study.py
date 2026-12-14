"""Regression and leakage-isolation tests for the standalone study."""
import copy, random, unittest
from collections import Counter
import numpy as np
import torch
import experiment as e
from data_decode import load, encode_record, fnv

class StudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.rows=load();cls.splits=e.build_splits(cls.rows)
    def test_data_integrity(self):
        self.assertEqual(len(self.rows),28)
        self.assertEqual(sum(len(r['sequences']) for r in self.rows),4741)
        self.assertEqual([sum(len(r['targets']) for r in self.rows if r['split']==i) for i in (0,1)],[41,15])
        for r in self.rows:self.assertEqual(fnv(encode_record(r)),r['checksum'])
    def test_split(self):
        a,b=self.splits['group'];self.assertEqual((len(a),len(b)),(22,6));self.assertFalse({e.feature_key(r) for r in a}&{e.feature_key(r) for r in b})
    def test_rewards_and_expert(self):
        for row in self.rows:
            o=e.Oracle(row)
            for target in row['targets']:
                self.assertTrue(o.success[target])
                shortest=min(o.success[target],key=lambda s:(len(s),s));p=()
                for i,f in enumerate(shortest):
                    self.assertEqual(o.label(p,target,f),1)
                    p+= (f,);r,done=o.reward(p,target,.5)
                    self.assertAlmostEqual(r,6-.5*(len(p)-2) if i==len(shortest)-1 else .2)
                    self.assertEqual(done,i==len(shortest)-1)
                self.assertTrue(o.hit(shortest,target))
                # Missing record is only a negative oracle reward, not a semantic claim.
                self.assertEqual(o.reward((999999,),target,.5),(-.1,True))
    def test_proposal_budget_and_sources(self):
        for mode in ('direct','augmented'):
            e.GRAPH_KIND=mode
            for row in self.rows:
                c=e.Contract(row);o=e.Oracle(row)
                self.assertFalse(hasattr(c,'prefixes'));self.assertFalse(hasattr(c,'sequences'))
                for cfg in e.CONFIGS:
                    g=e.Game(c,None,c.targets[0],random.Random(29),cfg)
                    while not g.done:g.step(0)
                    self.assertLessEqual(g.t,c.budget);self.assertEqual(g.sources['oracle'],0);self.assertLessEqual(len(g.p),4)
                    if cfg.graph==0:self.assertEqual(g.sources['graph'],0)
                g=e.Game(c,None,c.targets[0],random.Random(3),e.Config('test'))
                self.assertEqual(len(g.obs()),58)
                while not g.done:g.step(1)
                self.assertLessEqual(len(g.p),4)
    def test_test_oracle_is_not_generation_input(self):
        # Replace every held-out execution record by an empty label set. Same generated
        # candidates, proposal counts and rank selections must result. Hit labels may differ.
        train,test=self.splits['group'];e.GRAPH_KIND='augmented';cfg=e.Config('BC-50','bc');torch.manual_seed(1);model=e.ActorCritic()
        a,ar=e.evaluate(test,train,cfg,model,11,3)
        changed=copy.deepcopy(test)
        for r in changed:r['sequences']=[]
        b,br=e.evaluate(changed,train,cfg,model,11,3)
        for x,y in zip(a,b):self.assertEqual({k:v for k,v in x.items() if k!='recorded_hit'},{k:v for k,v in y.items() if k!='recorded_hit'})
        for x,y in zip(ar,br):self.assertEqual({k:v for k,v in x.items() if k not in ('hits','any_hit')},{k:v for k,v in y.items() if k not in ('hits','any_hit')})
        self.assertTrue(all(x['recorded_hit']==0 for x in b))
    def test_ranking(self):
        r=self.rows[0];c=e.Contract(r);g=c.targets[0];o=e.Oracle(r);p=sorted(o.success[g],key=lambda p:(len(p),p));pool=[p[0],p[0],p[-1],p[-1],p[-1]];lm=e.Bigram(self.rows[:20]);
        for mode in ('first','frequency','shortest','language','released-style','refined'):
            s=e.rank(pool,mode,c,g,lm);self.assertLessEqual(len(s),2);self.assertEqual(len(s),len(set(s)))
            if mode!='refined':self.assertTrue(set(s)<=set(pool))
        self.assertEqual(e.rank([], 'frequency',c,g,lm),[])

if __name__=='__main__':unittest.main(verbosity=2)
