# HTTP-class improvements: reading of the results (2026-12-19)

Pre-registration `docs/research/PREREG_http_class_improvement.md` (commit `02645f6`). Code under test: `e9d5fac` (flags A and B) plus `cbc7a8d` (one implementation fix, made before any evaluation: predicates are lifted innermost first, as the
pre-registration says). The numbers are in `summary.md` / `summary.json`, produced by `scripts/http_class_evaluation.py`. Default (old) behaviour is unchanged: on BUG-001 the old-mode ranking equals the canonical stored localization report row for row (30/30 rows,
the canonical file itself was not touched), and 66 existing localization/Necessity unit tests plus 10 new ones pass.

## Predictions versus outcomes (predictions were written before any new-mode result existed)
| prediction | outcome |
|---|---|
| B lifts BUG-002's predicate into the top tie group | **Confirmed.** Defect interval [5,17] -> [1,5], defect now in the top tie group (size 5). |
| B has no effect on BUG-003 | **Confirmed for the defect** (interval [5,78] -> [6,79], tie group still 74, not in the top group); but one more line joined the top group (4 -> 5). |
| B on BUG-001: tie +1 or no change | **Missed:** the defect's tie group grew from 15 to 17 (+2). |
| A: BUG-002's failing add becomes TRIGGER | **Wrong.** No trigger found on BUG-002. That add is the terminal POST, which the role classifier labels UNCLEAR by design before any mutation evidence counts. |
| A: BUG-003's failing add becomes a false TRIGGER | **Partly:** a false TRIGGER appeared on BUG-003 but on `i3` (the first `POST /cart/items`, before the checkout), not on the failing add; the true trigger `i4` (the earlier checkout) stays SETUP. |
| A: no mutation for TB-001/TB-003 (no integer body field), no isolation on TB-002 | **Confirmed.** TB-001 and TB-003 ran the same number of experiments as old mode; TB-002 ran 40 more experiments (224 vs 184) with no label change. |

## No-regression check on BUG-001 (pre-registered criteria)
- defect stays in the top tie group: **yes** (15 -> 17 lines);
- `hi` of the rank interval grows by at most 1: **no**, 15 -> 17 (+2) => **a regression by the pre-registered rule**;
- Necessity N1/N2 not worse: yes (no trigger found in either mode, no false trigger).
So BUG-001 is reported as a regression, mild in absolute terms (the defect was already inside a 15-line tie) but a regression by the rule I set.

## Net effect, descriptive (6 bugs, 6 localization suites; Necessity 3 DemoShop workflows + 30 TaskBoard workloads)
- **Localization (B):** the defect improved on 2 of 6 (BUG-002 tuning set, TB-003 evaluation set: [3,16] -> [1,3], tie group 14 -> 3, defect in the top group), was unchanged in kind on 1 (BUG-003), and got slightly worse on 3
  (BUG-001 hi +2; TB-001 [4,11] -> [5,12]; TB-002 [13,24] -> [14,24] with the top group 12 -> 13). The two improvements are the two bugs whose defect is a wrong *guard* (`if` on the quota / the stock boundary) that sits next to its consequence;
  the worse cases are where an unrelated guard on the failing path inherits a high score and joins the top group. The top-ranked line is in the defect's function after the change only where it already was; it never became so for BUG-003 or TaskBoard.
  No case reached a conservative top-1 or top-3 hit apart from TB-003's interval [1,3].
- **Necessity (A):** **no benefit measured.** It found 0 additional ground-truth triggers on 33 workflows and added 1 false trigger (BUG-003). It costs more experiments where it applies (BUG-001 11 -> 16, BUG-002 7 -> 10, BUG-003 9 -> 16, i.e. +43% to +78%; TB-002 +22%).
  The result matches the pre-registered limitation that an interaction can only become TRIGGER if it has an integer body field and is not the terminal mutating request; the true triggers in these bugs (an archive with no body, a reassign, a 5th creation, a checkout) fail one of those tests.
  A different design is needed (e.g. mutating the *observed values the failing step depends on*, or comparing state before and after each request); I did not try one, because the pre-registration allows only implementation fixes after the first look.

## What I would claim
B is a cheap, deterministic, opt-in aid for predicate defects; keep it behind the flag. A should not be recommended. Neither improvement changes the paper's central claims; both are reported as small, mixed, descriptive results.

## Caveats
N = 1 localization suite per bug (the 10 TaskBoard workloads share one suite, so they are not 10 independent localization samples); a tuning/evaluation split of 2 + 4 bugs; scenario suites are hand-written; the `defect line` is the first changed line of the evaluator-side fix; no significance tests (N too small).
The Necessity "old" labels for TaskBoard are the labels stored by the Task 2 pipeline run (`run_v2`); for DemoShop both modes were re-run live now.
