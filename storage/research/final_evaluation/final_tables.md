# Final evaluation tables

Method commit `039ef5c21b5b2647d3b49172032651bbb1cf4b07`, pre-registration `039ef5c`, final-set manifest sha256 `d2271f1c4014f2c8563b6d326835414cc1635602410f2db0520f63c4ad694203`. Each cell is a single run; N is shown.

## Visible-test discrimination (null-safe off vs on; v1 ingest; full un-minimised workflows)

| bug | id regime | N | discriminating off | discriminating on | off verdicts | on verdicts |
|---|---|---|---|---|---|---|
| BUG-001 | opaque | 10 | 0/10 | 0/10 | {'FALSE_FAILURE': 10} | {'FALSE_FAILURE': 10} |
| BUG-001 | sequential | 10 | 0/10 | 5/10 | {'FALSE_FAILURE': 10} | {'SUCCESS': 5, 'FALSE_FAILURE': 5} |
| TB-001 | opaque | 10 | 0/10 | 0/10 | {'FALSE_FAILURE': 10} | {'FALSE_FAILURE': 10} |
| TB-001 | sequential | 10 | 0/10 | 10/10 | {'FALSE_FAILURE': 10} | {'SUCCESS': 10} |
| TB-002 | opaque | 10 | 0/10 | 0/10 | {'FALSE_FAILURE': 10} | {'FALSE_FAILURE': 10} |
| TB-002 | sequential | 10 | 0/10 | 10/10 | {'FALSE_FAILURE': 10} | {'SUCCESS': 10} |
| TB-003 | opaque | 10 | 0/10 | 0/10 | {'FALSE_FAILURE': 10} | {'FALSE_FAILURE': 10} |
| TB-003 | sequential | 10 | 0/10 | 10/10 | {'FALSE_FAILURE': 10} | {'SUCCESS': 10} |

## Flow recall/precision, TaskBoard (v1 vs v2 graph, against declared flows; precision is a lower bound)

| bug | id regime | N | true | v1 recall | v1 precision | v2 recall | v2 precision |
|---|---|---|---|---|---|---|---|
| TB-001 | opaque | 10 | 38 | 31/38 | 31/31 | 38/38 | 38/38 |
| TB-001 | sequential | 10 | 29 | 0/29 | 0/0 | 29/29 | 29/29 |
| TB-002 | opaque | 10 | 74 | 53/74 | 53/53 | 74/74 | 74/74 |
| TB-002 | sequential | 10 | 76 | 0/76 | 0/0 | 76/76 | 76/76 |
| TB-003 | opaque | 10 | 25 | 22/25 | 22/22 | 25/25 | 25/25 |
| TB-003 | sequential | 10 | 22 | 0/22 | 0/0 | 22/22 | 22/22 |

## Pipeline stage table, TaskBoard (first 4 workloads per bug and regime)

| flags | bug | regime | N | reproduced | ReplayDD OK | Necessity OK | synthesis discriminating | C1 evidence_contains_defect | C1 named file has defect | leaks |
|---|---|---|---|---|---|---|---|---|---|---|
| off | TB-001 | opaque | 4 | 4 | 4 | 4 | 0 | 0/4 | 4/4 | 0 |
| off | TB-001 | sequential | 4 | 4 | 4 | 4 | 0 | 0/4 | 4/4 | 0 |
| off | TB-002 | opaque | 4 | 4 | 4 | 4 | 0 | 0/4 | 0/4 | 0 |
| off | TB-002 | sequential | 4 | 4 | 4 | 4 | 0 | 0/4 | 0/4 | 0 |
| off | TB-003 | opaque | 4 | 4 | 4 | 4 | 3 | 0/4 | 4/4 | 0 |
| off | TB-003 | sequential | 4 | 4 | 4 | 4 | 4 | 0/4 | 4/4 | 0 |
| nullsafe | TB-001 | opaque | 4 | 4 | 4 | 4 | 0 | 0/4 | 4/4 | 0 |
| nullsafe | TB-001 | sequential | 4 | 4 | 4 | 4 | 4 | 0/4 | 4/4 | 0 |
| nullsafe | TB-002 | opaque | 4 | 4 | 4 | 4 | 0 | 0/4 | 0/4 | 0 |
| nullsafe | TB-002 | sequential | 4 | 4 | 4 | 4 | 4 | 0/4 | 0/4 | 0 |
| nullsafe | TB-003 | opaque | 4 | 4 | 4 | 4 | 3 | 0/4 | 4/4 | 0 |
| nullsafe | TB-003 | sequential | 4 | 4 | 4 | 4 | 4 | 0/4 | 4/4 | 0 |
