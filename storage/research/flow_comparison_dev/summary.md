# Flow-mode comparison: summary

Method commit `44ae2cb5807dcde88e65fa81b0092dddc511af5f`; pre-registration `785f6b1`; set `dev`; results sha256 `e7b46e3c41b9c66567a22b28692583c4d498f7e67dd9800550bed60bb67a85e8`.
Oracle identical for all variants (v2 replay template). v1/v2 = the value graph a variant may search with. Descriptive statistics, small N.

## id regime: sequential  (workflows complete for all 7 variants: 21 of 21 started)

| variant | evaluations median [IQR] | dep-violating median | invalid-by-outcome median | final size median | 1-minimal verified |
|---|---|---|---|---|---|
| replaydd_v1 | 78.0 [43.0, 125.0] | 25.0 | 62.0 | 10.0 | 20/21 |
| replaydd_v2 | 28.0 [17.0, 31.0] | 0.0 | 9.0 | 15.0 | 8/21 |
| ddmin | 108.0 [76.0, 121.0] | 58.0 | 87.0 | 8.0 | 19/21 |
| ddmin_pinned | 105.0 [79.0, 129.0] | 56.0 | 88.0 | 8.0 | 18/21 |
| probdd | 56.0 [39.0, 66.0] | 23.0 | 37.0 | 12.0 | 10/21 |
| cdd_lite_v1 | 74.0 [47.0, 96.0] | 18.0 | 46.0 | 7.0 | 21/21 |
| cdd_lite_v2 | 41.0 [28.0, 60.0] | 0.0 | 22.0 | 5.0 | 21/21 |

Paired Wilcoxon (A minus B; negative = A lower; N pairs; rank-biserial r):

| A vs B | metric | N | median diff | A lower/higher/tie | p | r |
|---|---|---|---|---|---|---|
| replaydd_v2 vs replaydd_v1 | evaluations | 21 | -50.0 | 20/0/1 | 0.0001 | -1.00 |
| replaydd_v2 vs replaydd_v1 | dependency_violating | 21 | -25.0 | 20/0/1 | 0.0001 | -1.00 |
| replaydd_v2 vs replaydd_v1 | invalid_by_outcome | 21 | -51.0 | 20/0/1 | 0.0001 | -1.00 |
| replaydd_v2 vs replaydd_v1 | final_length | 21 | +2.0 | 6/12/3 | 0.0185 | +0.63 |
| replaydd_v2 vs cdd_lite_v2 | evaluations | 21 | -11.0 | 17/4/0 | 0.0004 | -0.88 |
| replaydd_v2 vs cdd_lite_v2 | dependency_violating | 21 | +0.0 | 0/0/21 | nan | +nan |
| replaydd_v2 vs cdd_lite_v2 | invalid_by_outcome | 21 | -10.0 | 20/1/0 | 0.0001 | -0.99 |
| replaydd_v2 vs cdd_lite_v2 | final_length | 21 | +10.0 | 0/20/1 | 0.0001 | +1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | evaluations | 21 | -24.0 | 17/0/4 | 0.0003 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | dependency_violating | 21 | -18.0 | 18/0/3 | 0.0002 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | invalid_by_outcome | 21 | -17.0 | 17/0/4 | 0.0003 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | final_length | 21 | -2.0 | 13/1/7 | 0.0018 | -0.92 |
| replaydd_v1 vs ddmin_pinned | evaluations | 21 | -16.0 | 15/6/0 | 0.1801 | -0.33 |
| replaydd_v1 vs ddmin_pinned | dependency_violating | 21 | -31.0 | 20/1/0 | 0.0006 | -0.85 |
| replaydd_v1 vs ddmin_pinned | invalid_by_outcome | 21 | -22.0 | 16/5/0 | 0.0273 | -0.55 |
| replaydd_v1 vs ddmin_pinned | final_length | 21 | +2.0 | 3/12/6 | 0.0386 | +0.60 |
| ddmin_pinned vs ddmin | evaluations | 21 | +0.0 | 9/10/2 | 0.4929 | +0.18 |
| ddmin_pinned vs ddmin | dependency_violating | 21 | -1.0 | 11/10/0 | 0.9861 | -0.00 |
| ddmin_pinned vs ddmin | invalid_by_outcome | 21 | +7.0 | 3/18/0 | 0.0260 | +0.55 |
| ddmin_pinned vs ddmin | final_length | 21 | +0.0 | 3/5/13 | 0.5657 | +0.22 |
| replaydd_v2 vs probdd | evaluations | 21 | -22.0 | 20/1/0 | 0.0001 | -0.99 |
| replaydd_v2 vs probdd | dependency_violating | 21 | -23.0 | 21/0/0 | 0.0001 | -1.00 |
| replaydd_v2 vs probdd | invalid_by_outcome | 21 | -23.5 | 21/0/0 | 0.0001 | -1.00 |
| replaydd_v2 vs probdd | final_length | 21 | +1.5 | 7/12/2 | 0.0239 | +0.59 |
| replaydd_v2 vs ddmin_pinned | evaluations | 21 | -66.0 | 21/0/0 | 0.0001 | -1.00 |
| replaydd_v2 vs ddmin_pinned | dependency_violating | 21 | -56.0 | 21/0/0 | 0.0001 | -1.00 |
| replaydd_v2 vs ddmin_pinned | invalid_by_outcome | 21 | -75.0 | 21/0/0 | 0.0001 | -1.00 |
| replaydd_v2 vs ddmin_pinned | final_length | 21 | +6.0 | 0/17/4 | 0.0003 | +1.00 |

Adoption rule for ReplayDD v2 (all three must hold): {'median_evals_lower': True, 'median_final_size_not_larger': False, 'one_minimal_rate_not_lower': False, 'all_hold': False}

Flow recovery vs the generator's declared id flows (pooled; precision is a lower bound):

- v1: recall 0/192 = 0.00; precision 0/9 = 0.00 (21 workflows)
- v2: recall 184/192 = 0.96; precision 184/193 = 0.95 (21 workflows)

Censored (hit the budget): w11_seed31011_long/replaydd_v1

