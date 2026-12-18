### ReplayDD vs baseline: paired Wilcoxon (descriptive)

| baseline | metric | N | median diff (RDD-base) | lower/higher/tie | p | rank-biserial |
|---|---|---|---|---|---|---|
| ddmin | evaluations | 21 | -3.0 | 13/8/0 | 0.5781 | -0.14 |
| ddmin | dependency_violating | 21 | -32.0 | 20/1/0 | 0.0005 | -0.87 |
| ddmin | invalid_by_outcome | 21 | +0.0 | 10/10/1 | 0.4665 | -0.19 |
| probdd | evaluations | 21 | +18.0 | 3/17/1 | 0.0003 | +0.92 |
| probdd | dependency_violating | 21 | -3.0 | 14/6/1 | 0.3131 | -0.26 |
| probdd | invalid_by_outcome | 21 | +16.0 | 5/14/2 | 0.0015 | +0.83 |
| cdd_lite | evaluations | 21 | +13.0 | 8/13/0 | 0.0456 | +0.50 |
| cdd_lite | dependency_violating | 21 | +9.0 | 3/17/1 | 0.0130 | +0.63 |
| cdd_lite | invalid_by_outcome | 21 | +16.0 | 5/15/1 | 0.0018 | +0.80 |
