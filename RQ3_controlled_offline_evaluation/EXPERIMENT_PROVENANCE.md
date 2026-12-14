# V5 controlled offline study: evidence and provenance

**Scope.** This is a new executed, controlled sequence-recovery study, not a re-execution of the historical 999-contract study. The revised manuscript retains the original integrated-system numerical summaries and distinguishes them from the new controlled study. The new study uses real encoded records released by the authors, not invented contracts or synthetic outcomes. It does not invoke an EVM, SMT solver, Solidity compiler, SmarTest or the historical PolicySym/SmartExecutor execution engine.

## Inputs and implementation

- Training repository: https://github.com/zqp542375/drl_learning/tree/15ee624e9335f49b1aa8b0be4296a8c23c418d53
- Data: `segen/contract_env_data/rl_small_dataset_contracts_data_for_env_construction_8_19_2024_8_in_integer.json`, Git blob `828c404565bda812b9e536b36eb90d327b205beb`.
- Splits: `segen/contract_env_data/contract_info.py`, Git blob `8d992068326a774fec54f86725045edabe7003b8`.
- Data were retrieved through the GitHub interface, compactly extracted and transferred with per-record checksums. The reconstructed snapshot SHA-256 is `efbac66e1fb0015eedf6e10305f7569a260f485c207fb78119359e0b87efe20c`; all 28 record checksums and decode/encode round trips passed. `extract_snapshot.py` can reconstruct it from a local pinned clone and check the Git blob hashes and the final SHA-256. The full upstream clone was not available locally, so the extraction command against a local clone was not executed here.
- Released augmented graph source: https://github.com/zqp542375/policySym/blob/22327919e2fa252acb178e05becddcc6b6ceaf28/rl/env_data_preparation/fwrg_manager.py (blob `a0cb28a9c98fb7ed198e67b71ba8c95495e83932`). Training counterpart: `segen/env_data_preparation/fwrg_manager.py` at the pinned training commit (blob `d755a1498706e34fd4f1dcb813aab494790b358d`). The source-derived port preserves the main target-path augmentation and the training large-bucket skip; it is not a byte-identical import, and sorted IDs and defensive handling of path merging are explicit port decisions.
- 4741 distinct within-record sequences, 20/8 public split (41/15 contract-target pairs), 22/6 fixed grouped split (41/15 pairs). Public split: 5 of 6 distinct test input signatures also occur in training. Two test records duplicate training inputs and sequence sets. Two HoloToken test variants duplicate one another. Grouped split: 16 train and 5 test groups, zero exact feature-signature overlap. This is not a clone-free or independent dataset; test targets and starts are cached and the upstream vocabulary is precomputed.
- Shared policies use the 58-component input, controlled probability dispenser, 4-call bound, bounded prefix reward, and fixed accepted-prefix output. Unlike the released system, the probability mixture is explicit, test generator receives no sequence labels, and ranking is restricted to goal-completed candidates. No test-derived feasibility feedback is used during inference. The public cached start/target lists and encoded features remain a limitation.

## Executed runs

| Set | Graph | Learned-policy transitions per run | Configurations | Splits | Seeds | Evaluation episodes |
|---|---|---:|---:|---:|---:|---:|
| `results` | direct write/read | 16384 | 14 | 2 | 3 | 25200 |
| `results_65536` | direct write/read | 65536 | 14 | 2 | 3 | 25200 |
| `results_augmented` | released-style augmented port | 65536 | 14 | 2 | 3 | 25200 |
| Total | | | | | | 75600 |

There are 252 configuration/seed evaluations, 198 learned-policy runs, 9732096 training transitions and 22680 rank-evaluation rows. Repeated nonlearned controls across budgets are not independent new experiments. Evaluation uses 20 episodes per target and seed. All three stages are retained, including unfavorable outcomes. The larger budget and augmented-graph protocol were added as follow-up sensitivity checks, not selected because they favored PPO. The primary tables use the augmented port for proximity to the released graph. The direct-graph results are reported in text and fully included in the archive.

## Findings and limitations

- Augmented graph, 65536 steps, 50% requested graph probability: public/grouped mean hit rates: PPO 34.7/27.2%, BC 57.7/35.6%, random acceptance 28.2/23.1%, accept all 29.9/22.8%, graph rule 39.9/29.0%. The same matched learners favor BC in both direct-graph budget sets. These are bounded recorded-prefix recovery outcomes, not vulnerability accuracy or evidence of universal BC superiority.
- Graph-request sweep, public: 23.7, 26.6, 34.7, 37.4, 47.0%; grouped: 17.6, 20.4, 27.2, 31.4, 35.2%. Realized grouped shares: 0, 22.7, 44.7, 68.1, 93.6%; graph-only and random-only (nonforced draws, no oracle-derived training proposals) 35.3/19.1% on grouped split. The study does not establish an optimal online mixture. A missing recorded sequence can be feasible.
- The length penalty does not consistently shorten successful paths. No-oracle proposal ablation gives a similar grouped mean. Removing target forcing reduces the grouped hit rate to 16.2%. Results expose the value of the surrounding heuristic rather than proving all components necessary.
- Same-pool top-two target-batch hits: frequency 75.6/64.4%, learned bigram 93.3/53.3%, first-seen 55.6/51.1%, shortest 71.1/64.4%, released-style 71.1/60.0%, refined 73.3/60.0%. The learned ranker is not SmarTest, and the public split overlap makes its apparent advantage particularly fragile.
- Runtime metadata records local CPU worker wall-clock time. Workers ran concurrently; these timings are not fair resource-normalized comparisons and do not replace original oracle-construction/SGUARD training costs. No statistical claims based on treating repeated episodes as independent contracts are made. Mean and sample SD are calculated across 3 seed-level rates.

## Reproduction and quality checks

- Source data FNV checksums, decoding, split and reward/expert unit tests, budget/source tests, and ranking tests passed (6 tests). Test isolation regression removed all held-out sequence labels and produced identical generation and ranking, differing only in labels.
- Raw-record audit verified all 252 run records, 75600 episodes, sequence/goal/oracle hit labels, budgets, proposal sources, 22680 ranking rows and aggregation. No inference proposal was marked as oracle-derived.
- Fresh training of augmented/group/seed 11 PPO and BC produced identical model tensors, episode CSVs and ranking CSVs. This tests two runs, not bit-exact reproducibility across every machine or library version.
- Tables 8-10 are generated by `make_tables.py` from the saved primary CSVs. Original Tables 1-7 retain their numerical values; the final revision labels them as historical summaries. All study source files, manifests, model weights, raw and aggregate CSVs, logs and tests are delivered separately in the experiments ZIP.
- SmarTest primary paper: https://www.usenix.org/conference/usenixsecurity21/presentation/so . Verified source: https://github.com/kupl/VeriSmart-public/tree/36d191eca5e82e52297ed78b2cf8ff2ce509f7d8 . The container lacked the required OCaml, Z3, solc and other upstream dependencies and DNS resolution failed. The paired-run logging harness is included and smoke-tested on dummy subprocesses, but **no actual SmarTest or full-engine run was completed**.
