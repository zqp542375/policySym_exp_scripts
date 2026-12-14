# PolicySym: RQ3 controlled offline evaluation

This artifact accompanies the revised manuscript, Section 5.6. The experiment is a controlled recorded-path recovery study; it does not invoke the EVM. All three executed configurations of graph construction/training budget, the per-run evaluation records, model weights, and reproducibility checks are retained.

## Reconstruct inputs and run

The extracted compact input is regenerated from the pinned public repository rather than redistributed here. Run the following commands in this directory, using Python with NumPy and CPU PyTorch installed (versions in requirements.txt and the manifests):

```bash
git clone https://github.com/zqp542375/drl_learning.git
 git -C drl_learning checkout 15ee624e9335f49b1aa8b0be4296a8c23c418d53
python extract_snapshot.py ./drl_learning --out snapshot.txt
python data_decode.py
python test_study.py
python audit_results.py
python make_tables.py ./generated_tables
```

The extraction script verifies the upstream Git blob hashes and expected compact dataset SHA-256. The raw results are in `results`, `results_65536`, and `results_augmented`. Use `experiment_direct_original.py` for the original direct-graph implementation, and `experiment.py` for the augmented port and current direct-mode implementation. To reproduce the runs in separate directories:

```bash
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python experiment.py --jobs 4 --updates 16 --graph direct --out rerun_direct_16384
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python experiment.py --jobs 4 --updates 64 --graph direct --out rerun_direct_65536
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python experiment.py --jobs 4 --updates 64 --graph augmented --out rerun_augmented
python reproduce_check.py
```

The three seeds are 11, 22 and 33. Training/evaluation settings, dependency versions, split definitions, and checksums are recorded in each manifest. The study's 58-dimensional models are not the historical 74-dimensional SGUARD models. `audit_results.py` checks the records rather than claiming to replay historical executions. Timing is worker elapsed time; it is not a resource-normalized comparison. See `EXPERIMENT_PROVENANCE.md` for the exact scope and verification status. Source attribution is in `THIRD_PARTY_NOTICE.md`.
