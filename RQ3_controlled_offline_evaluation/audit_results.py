"""Independently validate the saved records and reproduce table aggregates."""
import csv, json, math, statistics
from pathlib import Path
from collections import defaultdict, Counter
from data_decode import load
import experiment as e

HERE=Path(__file__).resolve().parent

def check(root):
    source=load(); row_by={r['key']:r for r in source}; oracles={r['key']:e.Oracle(r) for r in source}; splits=e.build_splits(source)
    total=Counter(); count=0
    for result in sorted(root.glob('*/*/seed_*/run.json')):
        meta=json.loads(result.read_text()); cfg=e.Config(**meta['config']); split=meta['split']; expected= {r['key']:r for r in splits[split][1]}; assert meta['seed'] in e.SEEDS
        expected_pairs={(r['key'],g) for r in expected.values() for g in r['targets']}; per=defaultdict(list)
        raw=list(csv.DictReader((result.parent/'episodes.csv').open())); rank=list(csv.DictReader((result.parent/'ranking.csv').open()))
        assert len(raw)==len(expected_pairs)*20
        for r in raw:
            key=r['contract'];g=int(r['target']);assert (key,g) in expected_pairs; seq=tuple(map(int,r['sequence'].split(';'))) if r['sequence'] else ()
            oracle=oracles[key]; data=row_by[key]; n=len(data['ids']); assert len(seq)==int(r['length'])<=4 and set(seq)<=set(data['ids'])
            complete=(len(seq)>=2 and seq[-1]==g);assert complete==bool(int(r['goal_completed']))
            assert int(r['recorded_hit'])==int(complete and seq in oracle.success[g]);assert int(r['oracle'])==0
            assert len(seq)<=int(r['proposals'])<=6*n-1
            assert sum(int(r[x]) for x in ('graph','random','fallback','forced'))==int(r['proposals'])
            if cfg.graph==0:assert int(r['graph'])==0
            if cfg.strict:assert int(r['fallback'])==0
            if not cfg.force:assert int(r['forced'])==0
            per[key,g].append((int(r['episode']),seq,complete))
        assert set(per)==expected_pairs and all(sorted(i for i,_,_ in v)==list(range(20)) for v in per.values())
        assert len(rank)==len(per)*6
        modes=defaultdict(set)
        for r in rank:
            key,g=r['contract'],int(r['target']);pool={s for _,s,comp in per[key,g] if comp};mode=r['ranker'];modes[key,g].add(mode)
            selected=[tuple(map(int,x.split(';'))) for x in r['sequences'].split('|')] if r['sequences'] else []
            assert len(selected)==int(r['selected'])<=2 and len(set(selected))==len(selected)
            assert int(r['unique_pool'])==len(pool)
            if mode!='refined':assert set(selected)<=pool
            assert sum(s in oracles[key].success[g] for s in selected)==int(r['hits']);assert bool(int(r['hits']))==bool(int(r['any_hit']))
        assert all(len(v)==6 for v in modes.values()) and set(modes)==expected_pairs
        # Every configured run must match the manifest and use the recorded budget.
        if cfg.method in ('ppo','bc'):
            assert meta['train_steps']==meta['train_updates']*e.N_ENV*e.ROLLOUT
            assert (result.parent/'model.pt').is_file()
            total['models']+=1
        else:assert meta['train_steps']==0
        total['steps']+=meta['train_steps'];total['episodes']+=len(raw);total['ranking_rows']+=len(rank);count+=1
    assert count==84
    saved=list(csv.DictReader((root/'per_seed.csv').open())); assert len(saved)==84
    assert sum(int(x['n']) for x in saved)==total['episodes'] and sum(int(x['train_steps']) for x in saved)==total['steps']
    for summary in csv.DictReader((root/'summary.csv').open()):
        a=[x for x in saved if x['split']==summary['split'] and x['method']==summary['method']];assert len(a)==3
        vals=[float(x['hit_pct']) for x in a];assert math.isclose(statistics.mean(vals),float(summary['hit_pct_mean']))
        assert math.isclose(statistics.stdev(vals),float(summary['hit_pct_sd']))
    print(root.name, 'verified',count,'runs,',dict(total))
    return total
if __name__=='__main__':
    t=Counter()
    for p in ('results','results_65536','results_augmented'):t.update(check(HERE/p))
    print('TOTAL',dict(t))
