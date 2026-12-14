"""Controlled OFFLINE policy/dispenser/ranking study on released sequence records.
Not an EVM execution experiment or a reproduction of the historical PPO checkpoint.
"""
import os
os.environ.setdefault('OMP_NUM_THREADS','1')
os.environ.setdefault('MKL_NUM_THREADS','1')
import argparse, csv, hashlib, json, math, random, statistics, time, platform
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from data_decode import load
from released_graph import augment_graph
GRAPH_KIND = "direct"

HERE=Path(__file__).resolve().parent
SEEDS=(11,22,33)
N_ENV=16
ROLLOUT=64
UPDATES=16
EPOCHS=4
BATCH=64
EPISODES=20
DIM=58
# This file defines the protocol before training. Changing any value requires rerunning.
@dataclass(frozen=True)
class Config:
    name: str
    method: str='ppo'
    graph: float=.5
    oracle: float=.5
    penalty: float=.5
    strict: bool=False
    force: bool=True

CONFIGS=[Config('PPO-50'),Config('BC-50','bc'),Config('Random-50','random'),Config('AcceptAll-50','all'),Config('GraphRule-50','rule'),Config('PPO-0',graph=0),Config('PPO-25',graph=.25),Config('PPO-75',graph=.75),Config('PPO-100',graph=1),Config('PPO-no-length',penalty=0),Config('PPO-no-oracle-proposal',oracle=0),Config('PPO-graph-only',graph=1,oracle=0,strict=True),Config('PPO-random-only',graph=0,oracle=0),Config('PPO-no-force',force=False)]

class Contract:
    """Only input features; intentionally no sequence labels or oracle fields."""
    def __init__(self,row,training=False):
        self.key=row['key']; self.ids=tuple(row['ids']); self.starts=tuple(row['starts']); self.targets=tuple(row['targets'])
        self.n=len(self.ids); self.budget=6*self.n-1
        self.context=np.asarray([x/80 for x in row['sv']]+[x/30 for x in row['cv']],dtype=np.float32)
        self.reads={f:set(r) for f,(r,w,x) in zip(self.ids,row['features'])}
        self.writes={f:set(w) for f,(r,w,x) in zip(self.ids,row['features'])}
        self.tokens={f:tuple(x) for f,(r,w,x) in zip(self.ids,row['features'])}
        self.vectors={f:np.asarray([f/(max(self.ids)+1)]+[x/80 for x in self.tokens[f]],dtype=np.float32) for f in self.ids}
        # Deliberately use unaugmented direct write/read edges, not upstream's augmented FWRG.
        self.children={f:tuple(g for g in self.ids if self.writes[f]&self.reads[g]) for f in self.ids}
        if GRAPH_KIND == "augmented":
            self.children=augment_graph(self.ids,self.starts,self.targets,self.children,training)
        assert all(x in self.ids for x in self.starts+self.targets)
    def observation(self,prefix,target,proposal):
        obs=np.zeros(DIM,dtype=np.float32);obs[:16]=self.context
        for i,f in enumerate(prefix):obs[16+7*i:23+7*i]=self.vectors[f]
        obs[44:51]=self.vectors[target];obs[51:58]=self.vectors[proposal]
        return obs
    def graph_options(self,prefix):return self.children[prefix[-1]] if prefix else self.starts

class Oracle:
    """Training/evaluation labels derived from *recorded* paths, not semantic validity."""
    def __init__(self,row):
        self.prefixes={tuple(s[:i]) for s in row['sequences'] for i in range(1,len(s)+1)}
        self.success={g:{p for p in self.prefixes if len(p)>=2 and p[-1]==g and g not in p[1:-1]} for g in row['targets']}
        # Oracle proposal pool: positions in recorded sequences containing target.
        self.proposals={g:{i:tuple(sorted({s[i] for s in row['sequences'] if g in s and len(s)>i})) for i in range(4)} for g in row['targets']}
        # For every accepted prefix choose actions on shortest remaining recorded successful paths.
        self.expert={}
        for g,seqs in self.success.items():
            short={}
            for s in sorted(seqs,key=lambda p:(len(p),p)):
                for i,f in enumerate(s):
                    p=s[:i]
                    if p not in short:short[p]=(len(s),set())
                    if len(s)==short[p][0]:short[p][1].add(f)
            self.expert[g]={p:frozenset(v[1]) for p,v in short.items()}
    def label(self,prefix,target,proposal):return int(proposal in self.expert[target].get(prefix,()))
    def reward(self,prefix,target,penalty):
        if prefix not in self.prefixes:return -.1,True
        if len(prefix)>=2 and prefix[-1]==target:return 6-penalty*(len(prefix)-2),True
        return .2,len(prefix)>=4
    def hit(self,sequence,target):return sequence in self.success[target]


def feature_key(row):
    fields=[row[x] for x in ('ids','sv','cv','features','starts','targets')]
    return hashlib.sha256(json.dumps(fields,separators=(',',':')).encode()).hexdigest()

def build_splits(rows):
    # Fixed, outcome-independent grouping of identical encoded input records.
    # This is not source-code clone detection; global vocabulary and cached metadata remain.
    groups=defaultdict(list)
    for r in rows:groups[feature_key(r)].append(r)
    keys=sorted(groups,key=lambda k:hashlib.sha256(('policysym-v5-fixed-group-split:'+k).encode()).hexdigest())
    k=max(1,round(len(keys)*.25)); testkeys=set(keys[:k]);
    orig=([r for r in rows if r['split']==0],[r for r in rows if r['split']==1])
    group=([r for r in rows if feature_key(r) not in testkeys],[r for r in rows if feature_key(r) in testkeys])
    assert not ({feature_key(r) for r in group[0]}&{feature_key(r) for r in group[1]})
    return {'public':orig,'group':group}

def propose(c,p,g,rng,cfg,oracle=None):
    """Returns candidate and its selected source. Empty strict graph => no proposal."""
    if cfg.force and len(p)==3:return g,'forced'
    if oracle is not None and cfg.oracle>0:
        pool=oracle.proposals[g][len(p)]
        if pool and rng.random()<cfg.oracle:return rng.choice(pool),'oracle'
    if rng.random()<cfg.graph:
        pool=c.graph_options(p)
        if pool:return rng.choice(pool),'graph'
        if cfg.strict:return None,'empty_graph'
        return rng.choice(c.ids),'fallback'
    return rng.choice(c.ids),'random'

class Game:
    def __init__(self,c,o,g,rng,cfg):
        self.c=c;self.o=o;self.g=g;self.rng=rng;self.cfg=cfg;self.p=();self.t=0;self.done=False;self.sources=Counter();self.next()
    def next(self):
        if self.t>=self.c.budget or len(self.p)>=4:self.done=True;self.q=None;return
        self.q,src=propose(self.c,self.p,self.g,self.rng,self.cfg,self.o)
        self.sources[src]+=1
        if self.q is None:self.done=True
    def obs(self):return self.c.observation(self.p,self.g,self.q)
    def label(self):
        assert self.o is not None
        return self.o.label(self.p,self.g,self.q)
    def step(self,a):
        assert not self.done
        self.t+=1; reward=0.
        if a:
            self.p=self.p+(self.q,)
            if self.o is not None:reward,self.done=self.o.reward(self.p,self.g,self.cfg.penalty)
            else:self.done=len(self.p)>=4 or (len(self.p)>=2 and self.q==self.g)
        if not self.done:self.next()
        return reward,self.done

class ActorCritic(nn.Module):
    def __init__(self):
        super().__init__();self.body=nn.Sequential(nn.Linear(DIM,64),nn.ReLU(),nn.Linear(64,64),nn.ReLU());self.actor=nn.Linear(64,2);self.value=nn.Linear(64,1)
        for layer in self.body:
            if isinstance(layer,nn.Linear):nn.init.orthogonal_(layer.weight,math.sqrt(2));nn.init.zeros_(layer.bias)
        nn.init.orthogonal_(self.actor.weight,.01);nn.init.zeros_(self.actor.bias);nn.init.orthogonal_(self.value.weight,1.);nn.init.zeros_(self.value.bias)
    def forward(self,x):h=self.body(x);return self.actor(h),self.value(h).squeeze(-1)


def train(train_rows,cfg,seed,updates=UPDATES):
    torch.manual_seed(seed);np_rng=np.random.default_rng(seed+819);rng=random.Random(seed+317)
    model=ActorCritic();opt=torch.optim.Adam(model.parameters(),lr=3e-4,eps=1e-5)
    train_cases=[(Contract(r,training=True),Oracle(r)) for r in train_rows]
    assert all(c.starts and c.targets for c,o in train_cases)
    def new_game():
        while True:
            c,o=rng.choice(train_cases);g=rng.choice(c.targets);game=Game(c,o,g,rng,cfg)
            if not game.done:return game
    games=[new_game() for _ in range(N_ENV)];obs=np.stack([g.obs() for g in games]);
    total_reward=0;completed=0;labels=0;positive=0;total_loss=0.;sources=Counter();start=time.perf_counter()
    for u in range(updates):
        xs=[];acts=[];logps=[];vals=[];rews=[];dones=[];ys=[]
        for _ in range(ROLLOUT):
            with torch.no_grad():
                logits,value=model(torch.from_numpy(obs));lp=F.log_softmax(logits,dim=-1); action=torch.multinomial(lp.exp(),1).squeeze(-1)
            if cfg.method=='bc':
                y=np.array([g.label() for g in games],dtype=np.int64);ys.append(y);positive+=int(y.sum());labels+=len(y)
                # Expert demonstrations with 10% uniformly random roll-in; label all visited states.
                a=np.where(np_rng.random(N_ENV)<.9,y,np_rng.integers(0,2,N_ENV))
            else:a=action.numpy()
            xs.append(obs.copy());acts.append(a.copy());logps.append(lp[range(N_ENV),a].numpy());vals.append(value.numpy());
            r=[];d=[]
            for i,game in enumerate(games):
                reward,done=game.step(int(a[i]));r.append(reward);d.append(done);total_reward+=reward
                if done:completed+=1;sources.update(game.sources);games[i]=new_game()
            rews.append(r);dones.append(d);obs=np.stack([g.obs() for g in games]);
        X=torch.tensor(np.asarray(xs).reshape(-1,DIM),dtype=torch.float32)
        A=torch.tensor(np.asarray(acts).reshape(-1),dtype=torch.long)
        old_lp=torch.tensor(np.asarray(logps).reshape(-1),dtype=torch.float32)
        V=np.asarray(vals);R=np.asarray(rews,dtype=np.float32);D=np.asarray(dones,dtype=np.float32)
        with torch.no_grad():nv=model(torch.from_numpy(obs))[1].numpy()
        adv=np.zeros_like(R);last=0.
        for i in range(ROLLOUT-1,-1,-1):
            delta=R[i]+.99*(1-D[i])*(nv if i==ROLLOUT-1 else V[i+1])-V[i]
            last=delta+.99*.95*(1-D[i])*last;adv[i]=last
        ret=torch.tensor((adv+V).reshape(-1),dtype=torch.float32)
        ad=torch.tensor(adv.reshape(-1),dtype=torch.float32);ad=(ad-ad.mean())/(ad.std(unbiased=False)+1e-8)
        Y=torch.tensor(np.asarray(ys).reshape(-1),dtype=torch.long) if cfg.method=='bc' else None
        for ep in range(EPOCHS):
            for ids in np_rng.permutation(len(X)).reshape(-1,BATCH):
                logits,v=model(X[ids]); lps=F.log_softmax(logits,dim=-1)
                if cfg.method=='bc':loss=F.cross_entropy(logits,Y[ids])
                else:
                    ratio=(lps[range(len(ids)),A[ids]]-old_lp[ids]).exp();z=ad[ids];entropy=-(lps.exp()*lps).sum(dim=1).mean()
                    loss=-torch.minimum(ratio*z,ratio.clamp(.8,1.2)*z).mean()+.5*F.mse_loss(v,ret[ids])-.01*entropy
                assert torch.isfinite(loss)
                opt.zero_grad();loss.backward();nn.utils.clip_grad_norm_(model.parameters(),.5);opt.step();total_loss=float(loss.detach())
    for g in games:sources.update(g.sources)
    return model,{'train_seconds':time.perf_counter()-start,'train_steps':updates*ROLLOUT*N_ENV,'train_completed_episodes':completed,'train_total_reward':total_reward,'expert_labels':labels,'expert_accepts':positive,'last_loss':total_loss,**{f'train_{k}':v for k,v in sources.items()}}


def action_for(game,model,rng,cfg):
    if cfg.method=='random':return int(rng.random()<.5)
    if cfg.method=='all':return 1
    if cfg.method=='rule':return int(game.q in game.c.graph_options(game.p) or (len(game.p)>=1 and game.q==game.g))
    with torch.no_grad(): prob=F.softmax(model(torch.from_numpy(game.obs()[None,:]))[0],dim=-1)[0,1].item()
    return int(rng.random()<prob)


def rank(pool,mode,c,g,language=None,k=2):
    # Pool contains goal-completed sequences only; no test labels are available here.
    count=Counter(pool);freq=sorted(count,key=lambda p:-count[p]);first=list(count)
    if mode=='first':return first[:k]
    if mode=='frequency':return freq[:k]
    if mode=='shortest':return sorted(freq,key=len)[:k]
    if mode=='language':return sorted(freq,key=lambda p:-language.score(c,p))[:k]
    # Adapted released ranking exceptions, k=2, applied to goal-completed pools.
    if len(freq)>k and k==2:
        if len(freq[0])==len(freq[1])==4:
            short=next((p for p in freq[k:] if len(p)==2),None)
            if short is not None:chosen=[freq[0],short]
            else:chosen=None
        else:chosen=None
        if chosen is None:
            repeated=[p for p in freq if len(p)==2 and len(set(p))==1]
            chosen=(repeated+freq[:max(0,k-len(repeated))])[:k] if repeated else freq[:k]
    else:chosen=freq[:k]
    if mode=='released-style':return list(dict.fromkeys(chosen))
    assert mode=='refined'
    refined=[]
    for p in chosen:
        if len(p)-len(set(p))>=2:p=tuple(dict.fromkeys(p[:-1]))+(p[-1],)
        if p not in refined:refined.append(p)
    return refined

class Bigram:
    """A learned, Laplace-smoothed sequence scorer on training-only feature tokens.
    Inspired by LM guidance, NOT SmarTest or its vulnerability language model.
    """
    def __init__(self,rows):
        self.pairs=Counter();self.prev=Counter();self.vocab=set();
        for row in rows:
            c=Contract(row,training=True);o=Oracle(row)
            for g in c.targets:
                for s in sorted(o.success[g]):
                    p=('START',)
                    for f in s:
                        tok=c.tokens[f];self.vocab.add(tok);self.pairs[p,tok]+=1;self.prev[p]+=1;p=tok
        self.size=len(self.vocab)+1
    def score(self,c,s):
        p=('START',);v=0.
        for f in s:
            tok=c.tokens[f] if c.tokens[f] in self.vocab else ('UNK',)
            v+=math.log((self.pairs[p,tok]+1)/(self.prev[p]+self.size));p=tok
        return v/len(s)


def evaluate(test_rows,train_rows,cfg,model,seed,episodes=EPISODES):
    # Discard oracle fields before constructing the game; labels only consulted after
    # the complete candidate pool and all ranking decisions are produced.
    language=Bigram(train_rows);out=[];rankout=[]
    for row in test_rows:
        c=Contract(row);label=Oracle(row)
        for g in c.targets:
            pool=[];detail=[]
            for i in range(episodes):
                # Common deterministic seed schedule across configurations; policy changes
                # trajectories, so proposal draws need not be identical after a decision diverges.
                base=int.from_bytes(hashlib.sha256(f'{seed}|{c.key}|{g}|{i}'.encode()).digest()[:8],'big');rng=random.Random(base); arng=random.Random(base^0x3fcafe)
                game=Game(c,None,g,rng,cfg);assert game.o is None
                while not game.done:game.step(action_for(game,model,arng,cfg))
                seq=game.p; completed=len(seq)>=2 and seq[-1]==g
                if completed:pool.append(seq)
                detail.append((i,seq,completed,game.t,dict(game.sources)))
            ranks={mode:rank(pool,mode,c,g,language) for mode in ('first','frequency','shortest','language','released-style','refined')}
            for i,seq,completed,t,src in detail:
                hit=int(completed and label.hit(seq,g))
                out.append(dict(contract=c.key,feature_group=feature_key(row),target=g,episode=i,sequence=';'.join(map(str,seq)),goal_completed=int(completed),recorded_hit=hit,length=len(seq),proposals=t,**{s:src.get(s,0) for s in ('graph','random','fallback','forced','oracle','empty_graph')}))
            for mode,selected in ranks.items():
                # Selection is fixed before looking up any test labels.
                hits=sum(label.hit(p,g) for p in selected)
                rankout.append(dict(contract=c.key,feature_group=feature_key(row),target=g,ranker=mode,selected=len(selected),hits=hits,any_hit=int(hits>0),unique_pool=len(set(pool)),sequences='|'.join(';'.join(map(str,p)) for p in selected)))
    return out,rankout


def run_one(task):
    global GRAPH_KIND
    split,cfg,seed,outdir,updates,episodes,GRAPH_KIND=task;torch.set_num_threads(1)
    train_rows,test_rows=build_splits(load())[split]
    if cfg.method in ('ppo','bc'):model,meta=train(train_rows,cfg,seed,updates)
    else:model=None;meta={'train_seconds':0.,'train_steps':0}
    start=time.perf_counter();rows,ranks=evaluate(test_rows,train_rows,cfg,model,seed,episodes);meta['evaluation_seconds']=time.perf_counter()-start
    # Persist weights, raw episode records, ranked pools and run metadata separately.
    d=Path(outdir)/split/cfg.name/f'seed_{seed}';d.mkdir(parents=True,exist_ok=True)
    if model is not None:torch.save(model.state_dict(),d/'model.pt')
    for data,filename in ((rows,'episodes.csv'),(ranks,'ranking.csv')):
        with open(d/filename,'w',newline='') as f:w=csv.DictWriter(f,fieldnames=data[0].keys());w.writeheader();w.writerows(data)
    meta.update(split=split,config=cfg.__dict__,graph_kind=GRAPH_KIND,seed=seed,train_contracts=len(train_rows),test_contracts=len(test_rows),test_targets=sum(len(r['targets']) for r in test_rows),episodes_per_target=episodes,train_updates=updates)
    (d/'run.json').write_text(json.dumps(meta,indent=2)+'\n')
    return split,cfg.name,seed,round(100*sum(r['recorded_hit'] for r in rows)/len(rows),2),round(meta['train_seconds'],2)


def summarize(outdir):
    d=Path(outdir);allruns=[];allranks=[];allraw=[]
    for f in sorted(d.glob('*/*/seed_*/run.json')):
        meta=json.loads(f.read_text());split=meta['split'];name=meta['config']['name'];seed=meta['seed'];rows=list(csv.DictReader((f.parent/'episodes.csv').open()));ranks=list(csv.DictReader((f.parent/'ranking.csv').open()));
        def avg(field,rs=rows):return statistics.mean(int(r[field]) for r in rs)
        # macro over contracts; equal weighting despite differing target counts.
        per=defaultdict(list)
        for r in rows:per[r['contract']].append(r)
        macro=statistics.mean(avg('recorded_hit',x) for x in per.values());groups=defaultdict(list)
        for r in rows:groups[r['feature_group']].append(r)
        groupmacro=statistics.mean(avg('recorded_hit',x) for x in groups.values());hits=[r for r in rows if int(r['recorded_hit'])]
        assert all(int(r['oracle'])==0 for r in rows)
        h=sum(int(r['recorded_hit']) for r in rows);n=len(rows);goals=sum(int(r['goal_completed']) for r in rows)
        g=sum(int(r['graph']) for r in rows);u=sum(int(r['random'])+int(r['fallback']) for r in rows)
        row=dict(split=split,method=name,seed=seed,n=n,hits=h,hit_pct=100*h/n,macro_hit_pct=100*macro,group_macro_hit_pct=100*groupmacro,goal_pct=100*goals/n,success_len=statistics.mean(int(r['length']) for r in hits) if hits else None,mean_proposals=avg('proposals'),realized_graph_pct=100*g/(g+u) if g+u else None,train_seconds=meta['train_seconds'],train_steps=meta['train_steps']);allruns.append(row)
        for mode in sorted({r['ranker'] for r in ranks}):
            rr=[r for r in ranks if r['ranker']==mode];ns=sum(int(r['selected']) for r in rr);nh=sum(int(r['hits']) for r in rr)
            allranks.append(dict(split=split,method=name,seed=seed,ranker=mode,n=len(rr),targets_hit=sum(int(r['any_hit']) for r in rr),top2_pct=100*statistics.mean(int(r['any_hit']) for r in rr),selected=ns,hits=nh,precision_pct=100*nh/ns if ns else None))
        for r in rows:allraw.append(dict(split=split,method=name,seed=seed,**r))
    def write(rows,name):
        if rows:
            with (d/name).open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    write(allruns,'per_seed.csv');write(allranks,'ranking_per_seed.csv');write(allraw,'all_episodes.csv')
    sums=[];rsums=[]
    for split,name in sorted({(r['split'],r['method']) for r in allruns}):
        rows=[r for r in allruns if (r['split'],r['method'])==(split,name)]
        assert len(rows)==len(SEEDS),(split,name,len(rows))
        x=dict(split=split,method=name,seeds=len(rows),episodes=sum(r['n'] for r in rows),hits=sum(r['hits'] for r in rows))
        for key in ('hit_pct','macro_hit_pct','group_macro_hit_pct','goal_pct','success_len','mean_proposals','realized_graph_pct','train_seconds'):
            vs=[r[key] for r in rows if r[key] is not None];x[key+'_mean']=statistics.mean(vs) if vs else None;x[key+'_sd']=statistics.stdev(vs) if len(vs)>1 else None
        sums.append(x)
        for ranker in sorted({r['ranker'] for r in allranks if (r['split'],r['method'])==(split,name)}):
            rows2=[r for r in allranks if (r['split'],r['method'],r['ranker'])==(split,name,ranker)]
            x=dict(split=split,method=name,ranker=ranker,targets=sum(r['n'] for r in rows2),targets_hit=sum(r['targets_hit'] for r in rows2),selected=sum(r['selected'] for r in rows2),hits=sum(r['hits'] for r in rows2),top2_pct_mean=statistics.mean(r['top2_pct'] for r in rows2),top2_pct_sd=statistics.stdev(r['top2_pct'] for r in rows2));rsums.append(x)
    write(sums,'summary.csv');write(rsums,'ranking_summary.csv')
    return sums,rsums


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',type=Path,default=HERE/'results');ap.add_argument('--jobs',type=int,default=4);ap.add_argument('--updates',type=int,default=UPDATES);ap.add_argument('--episodes',type=int,default=EPISODES);ap.add_argument('--split',choices=['both','public','group'],default='both');ap.add_argument('--graph',choices=['direct','augmented'],default='direct');ap.add_argument('--summarize-only',action='store_true');args=ap.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    if args.summarize_only:summarize(args.out);return
    rows=load();splits=build_splits(rows);selected=list(splits) if args.split=='both' else [args.split]
    manifest={'source_commit':'15ee624e9335f49b1aa8b0be4296a8c23c418d53','source_blob':'828c404565bda812b9e536b36eb90d327b205beb','snapshot_sha256':hashlib.sha256((HERE/'snapshot.txt').read_bytes()).hexdigest(),'seeds':SEEDS,'updates':args.updates,'rollout':ROLLOUT,'n_env':N_ENV,'epochs':EPOCHS,'batch':BATCH,'episodes':args.episodes,'python':platform.python_version(),'numpy':np.__version__,'torch':torch.__version__,'device':'CPU','workers':args.jobs,'graph_kind':args.graph,'configs':[c.__dict__ for c in CONFIGS],'splits':{s:{'train':[r['key'] for r in a],'test':[r['key'] for r in b],'train_targets':sum(len(r['targets']) for r in a),'test_targets':sum(len(r['targets']) for r in b),'train_groups':len({feature_key(r) for r in a}),'test_groups':len({feature_key(r) for r in b}),'overlap_groups':len({feature_key(r) for r in a}&{feature_key(r) for r in b})} for s,(a,b) in splits.items()}}
    (args.out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps({s:{k:v for k,v in manifest['splits'][s].items() if k not in ('train','test')} for s in selected}),flush=True)
    # All methods on both fixed splits; do not tune using test outcomes.
    tasks=[(s,c,seed,str(args.out),args.updates,args.episodes,args.graph) for s in selected for c in CONFIGS for seed in SEEDS]
    with ProcessPoolExecutor(max_workers=args.jobs) as ex:
        fs=[ex.submit(run_one,t) for t in tasks]
        for f in as_completed(fs):print('DONE',*f.result(),flush=True)
    sums,_=summarize(args.out);print('Complete:',len(sums),'split/method comparisons',flush=True)
if __name__=='__main__':main()
