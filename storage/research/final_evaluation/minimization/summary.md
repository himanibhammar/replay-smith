# Flow-mode comparison: summary

Method commit `039ef5c21b5b2647d3b49172032651bbb1cf4b07`; pre-registration `039ef5c`; set `final`; results sha256 `379b05cf47f940a720b5f480b83073d572cd3f1d6e4f1ff8520e06e569605398`.
Oracle identical for all variants (v2 replay template). v1/v2 = the value graph a variant may search with. Descriptive statistics, small N.

## id regime: opaque  (workflows complete for all 7 variants: 8 of 8 started)

| variant | evaluations median [IQR] | dep-violating median | invalid-by-outcome median | final size median | 1-minimal verified |
|---|---|---|---|---|---|
| replaydd_v1 | 79.0 [44.0, 91.0] | 0.0 | 48.5 | 10.5 | 5/8 |
| replaydd_v2 | 33.5 [21.5, 39.5] | 0.0 | 8.5 | 14.0 | 4/8 |
| ddmin | 105.5 [83.0, 138.5] | 60.5 | 83.0 | 7.0 | 6/8 |
| ddmin_pinned | 113.0 [85.2, 138.0] | 68.5 | 93.5 | 9.0 | 5/8 |
| probdd | 54.2 [40.9, 65.0] | 22.5 | 33.2 | 11.5 | 2/8 |
| cdd_lite_v1 | 62.0 [49.2, 78.0] | 1.5 | 30.0 | 5.0 | 8/8 |
| cdd_lite_v2 | 49.0 [39.2, 62.5] | 0.0 | 25.5 | 5.0 | 8/8 |

Paired Wilcoxon (A minus B; negative = A lower; N pairs; rank-biserial r):

| A vs B | metric | N | median diff | A lower/higher/tie | p | r |
|---|---|---|---|---|---|---|
| replaydd_v2 vs replaydd_v1 | evaluations | 8 | -41.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs replaydd_v1 | dependency_violating | 8 | +0.0 | 3/0/5 | 0.2500 | -1.00 |
| replaydd_v2 vs replaydd_v1 | invalid_by_outcome | 8 | -37.0 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs replaydd_v1 | final_length | 8 | +4.0 | 0/6/2 | 0.0312 | +1.00 |
| replaydd_v2 vs cdd_lite_v2 | evaluations | 8 | -23.5 | 7/1/0 | 0.0156 | -0.94 |
| replaydd_v2 vs cdd_lite_v2 | dependency_violating | 8 | +0.0 | 0/0/8 | nan | +nan |
| replaydd_v2 vs cdd_lite_v2 | invalid_by_outcome | 8 | -18.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs cdd_lite_v2 | final_length | 8 | +10.0 | 0/8/0 | 0.0078 | +1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | evaluations | 8 | -12.0 | 7/0/1 | 0.0156 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | dependency_violating | 8 | -1.5 | 4/0/4 | 0.1250 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | invalid_by_outcome | 8 | -4.5 | 6/0/2 | 0.0312 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | final_length | 8 | +0.0 | 3/0/5 | 0.2500 | -1.00 |
| replaydd_v1 vs ddmin_pinned | evaluations | 8 | -32.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v1 vs ddmin_pinned | dependency_violating | 8 | -68.0 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v1 vs ddmin_pinned | invalid_by_outcome | 8 | -44.0 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v1 vs ddmin_pinned | final_length | 8 | +0.0 | 3/3/2 | 0.5625 | +0.33 |
| ddmin_pinned vs ddmin | evaluations | 8 | +0.0 | 4/4/0 | 0.9688 | +0.03 |
| ddmin_pinned vs ddmin | dependency_violating | 8 | +1.5 | 3/5/0 | 0.6406 | +0.22 |
| ddmin_pinned vs ddmin | invalid_by_outcome | 8 | +5.5 | 2/6/0 | 0.2969 | +0.44 |
| ddmin_pinned vs ddmin | final_length | 8 | +0.0 | 3/2/3 | 0.8125 | -0.27 |
| replaydd_v2 vs probdd | evaluations | 8 | -21.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs probdd | dependency_violating | 8 | -22.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs probdd | invalid_by_outcome | 8 | -26.2 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs probdd | final_length | 8 | +2.5 | 3/5/0 | 0.1484 | +0.61 |
| replaydd_v2 vs ddmin_pinned | evaluations | 8 | -79.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs ddmin_pinned | dependency_violating | 8 | -68.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs ddmin_pinned | invalid_by_outcome | 8 | -85.0 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs ddmin_pinned | final_length | 8 | +4.5 | 0/7/1 | 0.0156 | +1.00 |

Adoption rule for ReplayDD v2 (all three must hold): {'median_evals_lower': True, 'median_final_size_not_larger': False, 'one_minimal_rate_not_lower': False, 'all_hold': False}

Flow recovery vs the generator's declared id flows (pooled; precision is a lower bound):

- v1: recall 51/64 = 0.80; precision 51/53 = 0.96 (8 workflows)
- v2: recall 64/64 = 1.00; precision 64/66 = 0.97 (8 workflows)

## id regime: sequential  (workflows complete for all 7 variants: 8 of 8 started)

| variant | evaluations median [IQR] | dep-violating median | invalid-by-outcome median | final size median | 1-minimal verified |
|---|---|---|---|---|---|
| replaydd_v1 | 69.0 [49.0, 127.5] | 22.0 | 47.0 | 11.5 | 7/8 |
| replaydd_v2 | 24.5 [16.8, 40.0] | 0.0 | 5.0 | 15.5 | 3/8 |
| ddmin | 114.5 [67.2, 120.2] | 66.0 | 88.5 | 6.0 | 7/8 |
| ddmin_pinned | 99.5 [65.8, 123.5] | 60.5 | 80.0 | 6.5 | 7/8 |
| probdd | 53.0 [36.1, 70.8] | 22.8 | 35.2 | 10.2 | 4/8 |
| cdd_lite_v1 | 85.0 [58.0, 148.5] | 26.0 | 51.5 | 8.5 | 8/8 |
| cdd_lite_v2 | 40.0 [29.5, 54.8] | 0.0 | 19.5 | 4.0 | 8/8 |

Paired Wilcoxon (A minus B; negative = A lower; N pairs; rank-biserial r):

| A vs B | metric | N | median diff | A lower/higher/tie | p | r |
|---|---|---|---|---|---|---|
| replaydd_v2 vs replaydd_v1 | evaluations | 8 | -48.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs replaydd_v1 | dependency_violating | 8 | -22.0 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs replaydd_v1 | invalid_by_outcome | 8 | -43.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs replaydd_v1 | final_length | 8 | +3.0 | 3/5/0 | 0.1719 | +0.58 |
| replaydd_v2 vs cdd_lite_v2 | evaluations | 8 | -11.0 | 7/1/0 | 0.0156 | -0.94 |
| replaydd_v2 vs cdd_lite_v2 | dependency_violating | 8 | +0.0 | 0/0/8 | nan | +nan |
| replaydd_v2 vs cdd_lite_v2 | invalid_by_outcome | 8 | -9.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs cdd_lite_v2 | final_length | 8 | +10.0 | 0/8/0 | 0.0078 | +1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | evaluations | 8 | -45.5 | 7/0/1 | 0.0156 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | dependency_violating | 8 | -26.0 | 8/0/0 | 0.0078 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | invalid_by_outcome | 8 | -38.0 | 7/0/1 | 0.0156 | -1.00 |
| cdd_lite_v2 vs cdd_lite_v1 | final_length | 8 | -4.0 | 6/0/2 | 0.0312 | -1.00 |
| replaydd_v1 vs ddmin_pinned | evaluations | 8 | -10.0 | 5/3/0 | 0.4609 | -0.33 |
| replaydd_v1 vs ddmin_pinned | dependency_violating | 8 | -26.0 | 7/1/0 | 0.1484 | -0.61 |
| replaydd_v1 vs ddmin_pinned | invalid_by_outcome | 8 | -15.5 | 7/1/0 | 0.1953 | -0.56 |
| replaydd_v1 vs ddmin_pinned | final_length | 8 | +3.0 | 0/8/0 | 0.0078 | +1.00 |
| ddmin_pinned vs ddmin | evaluations | 8 | +0.0 | 4/4/0 | 0.9844 | -0.03 |
| ddmin_pinned vs ddmin | dependency_violating | 8 | +0.5 | 4/4/0 | 0.9453 | -0.06 |
| ddmin_pinned vs ddmin | invalid_by_outcome | 8 | +5.0 | 3/4/1 | 0.5938 | +0.25 |
| ddmin_pinned vs ddmin | final_length | 8 | +0.0 | 2/1/5 | 0.7500 | -0.33 |
| replaydd_v2 vs probdd | evaluations | 8 | -24.2 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs probdd | dependency_violating | 8 | -22.8 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs probdd | invalid_by_outcome | 8 | -23.8 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs probdd | final_length | 8 | +3.5 | 2/6/0 | 0.0781 | +0.72 |
| replaydd_v2 vs ddmin_pinned | evaluations | 8 | -65.0 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs ddmin_pinned | dependency_violating | 8 | -60.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs ddmin_pinned | invalid_by_outcome | 8 | -69.5 | 8/0/0 | 0.0078 | -1.00 |
| replaydd_v2 vs ddmin_pinned | final_length | 8 | +7.0 | 0/7/1 | 0.0156 | +1.00 |

Adoption rule for ReplayDD v2 (all three must hold): {'median_evals_lower': True, 'median_final_size_not_larger': False, 'one_minimal_rate_not_lower': False, 'all_hold': False}

Flow recovery vs the generator's declared id flows (pooled; precision is a lower bound):

- v1: recall 0/68 = 0.00; precision 0/3 = 0.00 (8 workflows)
- v2: recall 68/68 = 1.00; precision 68/71 = 0.96 (8 workflows)

Censored (hit the budget): f_ds_seq_02_seed61002_long/replaydd_v1

