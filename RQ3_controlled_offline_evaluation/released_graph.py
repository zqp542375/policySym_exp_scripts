"""Target-conditioned graph augmentation adapted from the released PolicySym graph.

Based on rl/env_data_preparation/fwrg_manager.py at analysis commit
22327919e2fa252acb178e05becddcc6b6ceaf28 (MIT; see THIRD_PARTY_NOTICE.md).
The training counterpart skips path buckets of >=100 paths. This standalone
port uses sorted function IDs and explicitly preserves the source's first-node
self-loop behavior. It is a source-derived port, not a byte-identical import.
"""
from collections import defaultdict
from copy import deepcopy


def _target_paths(starts, targets, graph):
    paths_by_target={}
    for start in starts:
        complete=[];paths=[[start]]
        for _ in range(3):
            derived=[]
            for p in paths:
                children=graph.get(p[-1],())
                if not children:
                    if p not in complete:complete.append(p)
                else:
                    for child in children:
                        if child in p:
                            # The source mutates a one-node path for its self-edge.
                            if child==p[0] and len(p)==1:p.append(child)
                            if p not in complete:complete.append(p)
                        else:derived.append(p+[child])
            paths=derived
        complete+=paths
        for p in complete:
            for i,f in enumerate(p):
                if f in targets and i>0:
                    paths=paths_by_target.setdefault(f,{}).setdefault(i,[])
                    if p[:i+1] not in paths:paths.append(p[:i+1])
    return paths_by_target


def _merge_edges(a,b,common):
    if len(a)>len(b):a,b=b,a
    edges=[];f1=t1=f2=t2=-1;idx2=0
    for idx,e in enumerate(a):
        if e not in common:
            if t1==-1:t1=idx
            f1=idx
        else:
            i=idx2-1
            for i in range(idx2,len(b)):
                if b[i]!=e:
                    if t2==-1:t2=i
                    f2=i
                else:break
            if min(f1,t1,f2,t2)>=0:edges.extend(((b[f2],a[t1]),(a[f1],b[t2])))
            idx2=i+1;f1=t1=f2=t2=-1
    if min(t1,f1)>=0 and idx2<len(b):
        for i in range(idx2,len(b)):
            if b[i]!=e:
                if t2==-1:t2=i
                f2=i
            else:break
        if min(f2,t2)>=0:edges.extend(((b[f2],a[t1]),(a[f1],b[t2])))
    return edges


def augment_graph(ids,starts,targets,direct,training):
    paths=_target_paths(starts,targets,direct)
    edges={}
    def add(a,b):
        if b not in edges.setdefault(a,[]):edges[a].append(b)
    for buckets in paths.values():
        for ps in buckets.values():
            for p in ps:
                for a,b in zip(p,p[1:]):add(a,b)
    for buckets in paths.values():
        prefixes=[p[:-1] for ps in buckets.values() if not (training and len(ps)>=100) for p in ps]
        for i,a in enumerate(prefixes):
            for b in prefixes[i+1:]:
                short,long=(a,b) if len(a)<=len(b) else (b,a)
                if all(f in long for f in short):continue
                common=[f for f in short if f in long]
                if not common:add(a[-1],b[0]);add(b[-1],a[0])
                else:
                    for f,t in _merge_edges(a,b,common):add(f,t)
    return {f:tuple(edges.get(f,())) for f in ids}
