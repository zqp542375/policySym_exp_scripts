"""Read compact, checksum-verified records of the pinned public small dataset.
The original JSON is not bundled. See README for source and extract script.
"""
import base64, json, hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parent

def fnv(b):
    h=2166136261
    for x in b:h=((h^x)*16777619)&0xffffffff
    return f'{h:08x}'

def varint(n):
    out=[]
    while n>=128:out.append(n%128+128);n//=128
    return out+[n]

def encode_record(row):
    ids=row['ids']; n=len(ids); idx={f:i for i,f in enumerate(ids)}
    codes=sorted(set(sum(n**i for i in range(1,len(seq)))+sum(idx[f]*n**(len(seq)-i-1) for i,f in enumerate(seq)) for seq in row['sequences']))
    b=[n,*ids,*row['sv'],*row['cv']]
    for r,w,x in row['features']: b += [len(r),*r,len(w),*w,*x]
    b += [len(row['starts']),*row['starts'],len(row['targets']),*row['targets']]
    diffs=[]; prev=0
    for x in codes:diffs.append(x-prev);prev=x
    runs=[]
    for x in diffs:
        if runs and runs[-1][0]==x:runs[-1][1]+=1
        else:runs.append([x,1])
    b+=varint(len(codes))
    for d,c in runs:b+=varint(d)+varint(c)
    return bytes(b)

def code_to_seq(code,ids):
    n=len(ids); l=1
    while code>=n**l:
        code-=n**l;l+=1
    assert l<=4
    seq=[0]*l
    for i in range(l-1,-1,-1):seq[i]=ids[code%n];code//=n
    return tuple(seq)

def decode(b):
    i=0
    def take(n):
        nonlocal i
        out=list(b[i:i+n]);i+=n;assert len(out)==n
        return out
    def vint():
        v=0;m=1
        while True:
            x=take(1)[0];v+=(x%128)*m
            if x<128:return v
            m*=128
    n=take(1)[0];ids=take(n);sv=take(8);cv=take(8)
    features=[]
    for _ in ids:
        r=take(take(1)[0]);w=take(take(1)[0]);x=take(6);features.append([r,w,x])
    starts=take(take(1)[0]);targets=take(take(1)[0]);size=vint();codes=[];cur=0
    while len(codes)<size:
        d,c=vint(),vint();assert c>0
        for _ in range(c):cur+=d;codes.append(cur)
    assert len(codes)==size and len(set(codes))==size and i==len(b)
    return dict(ids=ids,sv=sv,cv=cv,features=features,starts=starts,targets=targets,sequences=[code_to_seq(c,ids) for c in codes])

def load(path=HERE/'snapshot.txt'):
    rows=[]
    for line in path.read_text().splitlines():
        split,k,h,s=line.split('|');b=base64.b64decode(s,validate=True);assert fnv(b)==h,(k,h,fnv(b));r=decode(b);assert encode_record(r)==b
        r.update(key=k,split=int(split),checksum=h);rows.append(r)
    assert len(rows)==28 and sum(r['split']==0 for r in rows)==20
    assert len({r['key'] for r in rows})==28
    return rows

if __name__ == '__main__':
    rows = load()
    print('Verified', len(rows), 'records and', sum(len(r['sequences']) for r in rows), 'distinct within-record sequences')
    print('SHA256:', hashlib.sha256((HERE/'snapshot.txt').read_bytes()).hexdigest())
