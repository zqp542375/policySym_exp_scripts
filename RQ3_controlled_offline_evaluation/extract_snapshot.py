"""Recreate the compact dataset from a local clone of the pinned upstream repository."""
import ast, argparse, base64, hashlib, json
from pathlib import Path
from data_decode import encode_record, fnv, load

COMMIT='15ee624e9335f49b1aa8b0be4296a8c23c418d53'
DATA='segen/contract_env_data/rl_small_dataset_contracts_data_for_env_construction_8_19_2024_8_in_integer.json'
INFO='segen/contract_env_data/contract_info.py'
BLOB='828c404565bda812b9e536b36eb90d327b205beb'
INFO_BLOB='8d992068326a774fec54f86725045edabe7003b8'
EXPECTED='efbac66e1fb0015eedf6e10305f7569a260f485c207fb78119359e0b87efe20c'

def git_blob(b):return hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()

def extract(repo,out):
    data=(repo/DATA).read_bytes();info=(repo/INFO).read_bytes()
    assert git_blob(data)==BLOB, 'Source JSON is not the pinned Git blob'
    assert git_blob(info)==INFO_BLOB, 'Split list is not the pinned Git blob'
    j=json.loads(data);ns={}
    names=('small_dataset_train_g_8_19','small_dataset_test_g_8_19')
    for node in ast.parse(info.decode()).body:
        if isinstance(node,ast.Assign):
            for t in node.targets:
                if isinstance(t,ast.Name) and t.id in names:ns[t.id]=ast.literal_eval(node.value)
    lines=[]
    for split,name in enumerate(names):
        for key in ns[name]:
            v=j[key];ids=sorted(map(int,v['function_data']))
            row=dict(ids=ids,sv=v['state_variables_selected'],cv=v['function_value_n0'],features=[[v['function_data'][str(i)][x] for x in ('reads','writes','vector_rw_in_concate')] for i in ids],starts=v['start_functions_in_integer'],targets=v['target_functions_in_integer'],sequences=v['function_sequences_in_integer'])
            b=encode_record(row);lines.append('|'.join([str(split),key,fnv(b),base64.b64encode(b).decode()]))
    result=('\n'.join(lines)+'\n').encode();digest=hashlib.sha256(result).hexdigest();assert digest==EXPECTED,(digest,EXPECTED)
    out.write_bytes(result);load(out);print('Verified source blobs and regenerated snapshot:',digest)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('repo',type=Path);p.add_argument('--out',type=Path,default=Path('snapshot.txt'));a=p.parse_args();extract(a.repo,a.out)
