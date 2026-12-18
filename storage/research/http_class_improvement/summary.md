# HTTP-class improvements: old vs new (descriptive; no p-values)

Pre-registration: `docs/research/PREREG_http_class_improvement.md`. Old = default behaviour; new = the two opt-in flags.

## Localization (one scenario suite per bug; rank interval over all covered lines)

| set | bug | mode | defect rank interval | defect tie group | top tie group size | defect in top tie group | top-1 line in defect function | all top-group lines in defect function |
|---|---|---|---|---|---|---|---|---|
| demoshop | BUG-001 | old | [1, 15] | 15 | 15 | True | True | True |
| demoshop | BUG-001 | new | [1, 17] | 17 | 17 | True | True | True |
| demoshop | BUG-002 | old | [5, 17] | 13 | 4 | False | True | True |
| demoshop | BUG-002 | new | [1, 5] | 5 | 5 | True | True | True |
| demoshop | BUG-003 | old | [5, 78] | 74 | 4 | False | False | False |
| demoshop | BUG-003 | new | [6, 79] | 74 | 5 | False | False | False |
| taskboard | TB-001 | old | [4, 11] | 8 | 3 | False | False | False |
| taskboard | TB-001 | new | [5, 12] | 8 | 4 | False | False | False |
| taskboard | TB-002 | old | [13, 24] | 12 | 12 | False | False | False |
| taskboard | TB-002 | new | [14, 24] | 11 | 13 | False | False | False |
| taskboard | TB-003 | old | [3, 16] | 14 | 2 | False | False | False |
| taskboard | TB-003 | new | [1, 3] | 3 | 3 | True | False | False |

## Necessity Map (trigger identification)

| set | bug | mode | n | ground-truth trigger labelled TRIGGER | false TRIGGER labels | experiments |
|---|---|---|---|---|---|---|
| demoshop | BUG-001 | old | 1 | no | 0 | 11 |
| demoshop | BUG-001 | new | 1 | no | 0 | 16 |
| demoshop | BUG-002 | old | 1 | no | 0 | 7 |
| demoshop | BUG-002 | new | 1 | no | 0 | 10 |
| demoshop | BUG-003 | old | 1 | no | 0 | 9 |
| demoshop | BUG-003 | new | 1 | no | 1 | 16 |
| taskboard | TB-001 | new | 10 | 0 | 0 | 173 |
| taskboard | TB-001 | old | 10 | 0 | 0 | 173 |
| taskboard | TB-002 | new | 10 | 0 | 0 | 224 |
| taskboard | TB-002 | old | 10 | 0 | 0 | 184 |
| taskboard | TB-003 | new | 10 | 0 | 0 | 170 |
| taskboard | TB-003 | old | 10 | 0 | 0 | 170 |

Old mode on BUG-001 reproduces the canonical stored localization report's ranking: **True** (30 rows compared).
