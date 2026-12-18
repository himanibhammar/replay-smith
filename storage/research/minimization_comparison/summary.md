# Minimization comparison: summary

Pre-registration commit `e6dbb4ccd5e9c93414dd6f528d49aa4ef472d8d4`; code tested `e6dbb4ccd5e9c93414dd6f528d49aa4ef472d8d4` (the tested code is the `34a7571` baselines + runner, unchanged since; `e6dbb4c` added only the pre-registration document).
Results file sha256 `bc5f4b12ac5efc0fa833a027f62208df16084d7030eecdca04511af033a8f849`. Workflows complete for all four algorithms: **21** (started 21); error records: 0.
Counting rules and hypotheses are in the pre-registration; every number below is computed from `results.jsonl` by `scripts/summarize_minimization_comparison.py`.
ReplayDD pins the failing request (and ddmin/probdd/cdd_lite do not): a confound declared in the pre-registration. N is small; the statistics are descriptive.

## Headline (per-workflow values; probdd = median of 3 reps)

| algorithm | evaluations median [IQR] | mean | dependency-violating median [IQR] | invalid-by-outcome median [IQR] | final length median | 1-minimal verified |
|---|---|---|---|---|---|---|
| replaydd | 78.0 [44.0, 140.0] | 96.9 | 25.0 [11.0, 47.0] | 62.0 [25.0, 106.0] | 10.0 | 20/21 (not minimal 0, unknown 1) |
| ddmin | 96.0 [66.0, 118.0] | 92.6 | 63.0 [40.0, 76.0] | 75.0 [45.0, 95.0] | 7.0 | 20/21 (not minimal 1, unknown 0) |
| probdd | 53.0 [37.0, 63.0] | 52.0 | 27.0 [19.0, 40.0] | 36.0 [23.0, 43.0] | 10.0 | 8/21 (not minimal 13, unknown 0) |
| cdd_lite | 72.0 [31.0, 91.0] | 64.1 | 16.0 [7.0, 24.0] | 40.0 [16.0, 54.0] | 6.0 | 21/21 (not minimal 0, unknown 0) |

## Paired comparison, ReplayDD vs each baseline (two-sided Wilcoxon signed-rank)

Difference = ReplayDD minus baseline, so **negative means ReplayDD is lower**. Rank-biserial in [-1, 1]; negative means ReplayDD tends lower.

| baseline | metric | N pairs | median diff | ReplayDD lower / higher / tie | Wilcoxon p | rank-biserial |
|---|---|---|---|---|---|---|
| ddmin | evaluations | 21 | -3.0 | 13 / 8 / 0 | 0.5781 | -0.14 |
| ddmin | dependency_violating | 21 | -32.0 | 20 / 1 / 0 | 0.0005 | -0.87 |
| ddmin | invalid_by_outcome | 21 | +0.0 | 10 / 10 / 1 | 0.4665 | -0.19 |
| ddmin | final_length | 21 | +2.0 | 0 / 16 / 5 | 0.0004 | +1.00 |
| probdd | evaluations | 21 | +18.0 | 3 / 17 / 1 | 0.0003 | +0.92 |
| probdd | dependency_violating | 21 | -3.0 | 14 / 6 / 1 | 0.3131 | -0.26 |
| probdd | invalid_by_outcome | 21 | +16.0 | 5 / 14 / 2 | 0.0015 | +0.83 |
| probdd | final_length | 21 | +0.0 | 4 / 2 / 15 | 0.9139 | +0.05 |
| cdd_lite | evaluations | 21 | +13.0 | 8 / 13 / 0 | 0.0456 | +0.50 |
| cdd_lite | dependency_violating | 21 | +9.0 | 3 / 17 / 1 | 0.0130 | +0.63 |
| cdd_lite | invalid_by_outcome | 21 | +16.0 | 5 / 15 / 1 | 0.0018 | +0.80 |
| cdd_lite | final_length | 21 | +4.0 | 0 / 19 / 2 | 0.0001 | +1.00 |

No multiplicity correction is applied; with N this small treat p-values as descriptive, not confirmatory.

## By workflow length band

### short (N=7)

| algorithm | evaluations median [IQR] | dep-violating median | invalid median | final length median |
|---|---|---|---|---|
| replaydd | 44.0 [38.0, 46.0] | 12.0 | 33.0 | 9.0 |
| ddmin | 61.0 [54.5, 76.5] | 44.0 | 43.0 | 6.0 |
| probdd | 37.0 [33.0, 40.5] | 19.0 | 23.0 | 9.0 |
| cdd_lite | 31.0 [27.5, 49.5] | 8.0 | 16.0 | 6.0 |

### medium (N=7)

| algorithm | evaluations median [IQR] | dep-violating median | invalid median | final length median |
|---|---|---|---|---|
| replaydd | 86.0 [66.5, 95.0] | 27.0 | 62.0 | 11.0 |
| ddmin | 96.0 [80.0, 113.0] | 61.0 | 75.0 | 8.0 |
| probdd | 54.0 [50.0, 60.0] | 29.0 | 37.0 | 12.0 |
| cdd_lite | 91.0 [60.5, 92.5] | 18.0 | 54.0 | 8.0 |

### long (N=6)

| algorithm | evaluations median [IQR] | dep-violating median | invalid median | final length median |
|---|---|---|---|---|
| replaydd | 179.5 [158.8, 200.2] | 58.5 | 140.0 | 13.0 |
| ddmin | 130.5 [116.8, 139.8] | 94.5 | 104.5 | 9.5 |
| probdd | 67.5 [63.0, 80.2] | 48.0 | 43.5 | 13.0 |
| cdd_lite | 75.0 [72.5, 109.8] | 23.0 | 45.0 | 6.5 |

### canonical (N=1)

| algorithm | evaluations median [IQR] | dep-violating median | invalid median | final length median |
|---|---|---|---|---|
| replaydd | 10.0 [10.0, 10.0] | 0.0 | 4.0 | 5.0 |
| ddmin | 31.0 [31.0, 31.0] | 14.0 | 20.0 | 5.0 |
| probdd | 14.0 [14.0, 14.0] | 4.0 | 9.0 | 5.0 |
| cdd_lite | 17.0 [17.0, 17.0] | 0.0 | 6.0 | 5.0 |

## Censored runs (hit the evaluation or time budget; evaluations are a lower bound)

- w11_seed31011_long / replaydd: 300 evaluations
