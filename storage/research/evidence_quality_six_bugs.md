| bug | flags | C0 tokens | C1 tokens | C1 evidence_contains_defect | failing-test section | defect rank interval (tie) | leaks |
|---|---|---|---|---|---|---|---|
| BUG-001 | off (27D, frozen) | 319 | 861 | True | True | [1, 15] (15) | 0 |
| BUG-001 | control-dependence loc. flag only | n/r | n/r | n/r | n/r | [1, 17] (17) | n/r |
| BUG-002 | off (27D, frozen) | 239 | 515 | True | True | [5, 17] (13) | 0 |
| BUG-002 | control-dependence loc. flag only | n/r | n/r | n/r | n/r | [1, 5] (5) | n/r |
| BUG-003 | off (27D, frozen) | 258 | 637 | False | True | [] (0) | 0 |
| BUG-003 | control-dependence loc. flag only | n/r | n/r | n/r | n/r | [6, 79] (74) | n/r |
| TB-001 | off (n=3) | [356, 368, 402] | [774, 810, 855] | 0/3 | 3/3 | [4, 11] (8) | 0 |
| TB-002 | off (n=3) | [351, 360, 367] | [818, 893, 842] | 0/3 | 3/3 | [13, 24] (12) | 0 |
| TB-003 | off (n=3) | [320, 362, 321] | [718, 775, 719] | 0/3 | 3/3 | [3, 16] (14) | 0 |
| TB-001 | v2 flows + null-safe + control-dep (n=3) | [356, 368, 402] | [797, 833, 878] | 0/3 | 3/3 | [5, 12] (8) | 0 |
| TB-002 | v2 flows + null-safe + control-dep (n=3) | [351, 360, 367] | [909, 922, 933] | 0/3 | 3/3 | [14, 24] (11) | 0 |
| TB-003 | v2 flows + null-safe + control-dep (n=3) | [320, 362, 321] | [718, 775, 719] | 0/3 | 3/3 | [1, 3] (3) | 0 |
| TB-001 | null-safe + control-dep (v1 ingest) (n=3) | [356, 368, 402] | [774, 810, 855] | 0/3 | 3/3 | [5, 12] (8) | 0 |
| TB-002 | null-safe + control-dep (v1 ingest) (n=3) | [351, 360, 367] | [818, 893, 842] | 0/3 | 3/3 | [14, 24] (11) | 0 |
| TB-003 | null-safe + control-dep (v1 ingest) (n=3) | [320, 362, 321] | [718, 775, 719] | 0/3 | 3/3 | [1, 3] (3) | 0 |
