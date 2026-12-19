# Final test set: rules (Prompt 32, Task A)

Written 2026-12-19 on branch `method-v2`, **before any method-v2 code**. Base: `research-completion` HEAD `974d195`.

## What it is
`storage/research/final_test_set/` holds workloads generated with seeds never used before, in two id regimes:

| app | bugs | per bug and regime | regimes | seed bases (fresh) |
|---|---|---|---|---|
| DemoShop | BUG-001 | 20 | sequential, opaque | 61000 / 62000 (development used 31000+ and a 20260 pilot) |
| TaskBoard | TB-001, TB-002, TB-003 | 10 | sequential, opaque | 71000 / 72000 (development used 52000+) |

`manifest.json` records the SHA-256 of every HAR, the generator's ground-truth id flows per workload, discarded seeds, and the generator commit.

## Id regimes
* `sequential`: the apps' normal small autoincrement ids (what development data used).
* `opaque`: **large non-colliding integers**, not UUIDs. Recorded through `scripts/opaque_asgi.py`, a wrapper that assigns ids from distinct offset ranges (cart items 70001+, carts 80001+, orders 90001+; TaskBoard tasks 70001+, comments 80001+, new projects 60001+). No app file was edited. They never collide with quantities, product ids, user ids or prices, which is the property the regime exists to provide. They are not hash-like strings, so conclusions about "opaque ids" are limited to this property.
* The replay target is always the normal app. A replay can therefore only resolve a recorded id by inferring the value flow.

## How workloads are verified
By re-execution, not by replay: the same steps run twice on fresh buggy apps must give identical status vectors with exactly one failing step (the last one). That check does not depend on any value-flow inference, so it cannot favour a method. Whether a particular graph mode can replay an opaque workload end to end is measured later and reported as a result (a workload a method cannot replay counts against that method, with the denominator shown).

## Rules
1. **Nothing in method development may read this directory.** Development data is every workload that existed before this commit (DemoShop `storage/research/minimization_comparison/workloads`, TaskBoard `storage/research/taskboard/workloads`), all of which has been seen.
2. Any script that reads it must call `scripts/final_guard.py:require_final(--final)`: it refuses without `--final`, refuses a dirty working tree, and returns the exact method commit that must be written into every output file. A test (`apps/backend/tests/test_final_test_set_guard.py`) fails if any other script mentions the directory.
3. The final evaluation runs **once** (Task F), after the method commit is frozen. If a bug in the evaluation code is found after seeing results, the first run is kept and labelled invalid, the bug is fixed, and the run is repeated; nothing else may be re-run.
4. The generator refuses to overwrite an existing manifest.
